"""Authenticated credential encryption (AES-256-GCM v2 + legacy v1 decrypt)."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_AES_NONCE_BYTES = 12


def derive_master_key(db_path: str) -> bytes:
    """Derive a 32-byte master key from NOEMA_MASTER_KEY / NOEMA_SECRET_KEY or local keyfile."""
    env_key = (
        os.environ.get("NOEMA_MASTER_KEY", "").strip()
        or os.environ.get("NOEMA_SECRET_KEY", "").strip()
    )
    if env_key:
        return hashlib.sha256(env_key.encode("utf-8")).digest()
    if db_path == ":memory:":
        return secrets.token_bytes(32)
    key_file = Path(db_path).resolve().parent / ".noema_key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_text(encoding="utf-8").strip()
        if raw:
            return hashlib.sha256(raw.encode("utf-8")).digest()
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return hashlib.sha256(generated.encode("utf-8")).digest()


def _legacy_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    chunks: list[bytes] = []
    counter = 0
    total = 0
    while total < length:
        digest = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        chunks.append(digest)
        total += len(digest)
        counter += 1
    return b"".join(chunks)[:length]


def _decrypt_v1(parts: list[str], master_key: bytes) -> str:
    if len(parts) != 5:
        raise ValueError("Unsupported encrypted datasource credential format.")
    nonce = bytes.fromhex(parts[2])
    cipher = bytes.fromhex(parts[3])
    tag = bytes.fromhex(parts[4])
    enc_key = hashlib.sha256(master_key + b"enc").digest()
    mac_key = hashlib.sha256(master_key + b"mac").digest()
    expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Datasource credential integrity check failed.")
    stream = _legacy_keystream(enc_key, nonce, len(cipher))
    plain = bytes(a ^ b for a, b in zip(cipher, stream, strict=True))
    return plain.decode("utf-8")


def encrypt_secret(plaintext: str, master_key: bytes) -> str:
    """Encrypt plaintext credentials using AES-256-GCM (enc:v2 format)."""
    aes_key = hashlib.sha256(master_key + b"aes256gcm").digest()
    nonce = secrets.token_bytes(_AES_NONCE_BYTES)
    ct = AESGCM(aes_key).encrypt(nonce, plaintext.encode("utf-8"), None)
    return f"enc:v2:{nonce.hex()}:{ct.hex()}"


def decrypt_secret(token: str, master_key: bytes) -> str:
    """Decrypt enc:v2 (AES-256-GCM) or legacy enc:v1 (XOR+HMAC) credential tokens."""
    parts = token.split(":")
    if len(parts) >= 2 and parts[0] == "enc" and parts[1] == "v2":
        if len(parts) != 4:
            raise ValueError("Unsupported encrypted datasource credential format.")
        try:
            nonce = bytes.fromhex(parts[2])
            ct = bytes.fromhex(parts[3])
            aes_key = hashlib.sha256(master_key + b"aes256gcm").digest()
            return AESGCM(aes_key).decrypt(nonce, ct, None).decode("utf-8")
        except (ValueError, InvalidTag) as exc:
            raise ValueError("Datasource credential integrity check failed.") from exc
    if len(parts) >= 2 and parts[0] == "enc" and parts[1] == "v1":
        return _decrypt_v1(parts, master_key)
    raise ValueError("Unsupported encrypted datasource credential format.")
