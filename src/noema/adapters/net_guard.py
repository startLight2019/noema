"""Outbound URL SSRF validation for LLM gateways and alert webhooks."""

from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlparse

_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "169.254.169.254",
        "fd00:ec2::254",
    }
)
_BLOCKED_SUFFIXES = (".local", ".internal", ".localhost")


def _parse_ip(raw_host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    clean = raw_host.split("%", 1)[0]
    try:
        return ipaddress.ip_address(clean)
    except ValueError:
        return None


def _is_always_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_link_local or ip.is_unspecified


def _is_private_or_reserved_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_reserved
        or ip.is_multicast
    )


def validate_outbound_url(url: str, *, block_private: bool | None = None) -> str:
    """Validate an outbound HTTP(S) URL against SSRF metadata/private network targets."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("出站 URL 必须为合法的 http:// 或 https:// 地址。")

    host = parsed.hostname.lower().rstrip(".")
    base_host = host.split("%", 1)[0]
    if base_host in _METADATA_HOSTS:
        raise ValueError(f"禁止访问云元数据或受限内网地址：{host}")

    strict = (
        block_private
        if block_private is not None
        else os.environ.get("NOEMA_BLOCK_PRIVATE_EGRESS", "").strip().lower()
        in {"1", "true", "yes"}
    )

    literal_ip = _parse_ip(host)
    if literal_ip is not None:
        if _is_always_blocked_ip(literal_ip):
            raise ValueError(f"禁止访问链路本地或未指定地址：{host}")
        if strict and _is_private_or_reserved_ip(literal_ip):
            raise ValueError(f"禁止访问内网或回环地址：{host}")
        return cleaned

    if strict:
        if host in {"localhost", "localhost.localdomain"} or host.endswith(_BLOCKED_SUFFIXES):
            raise ValueError(f"禁止访问内网或本地保留域名：{host}")
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise ValueError(f"无法解析出站主机名：{host}") from exc
        for info in infos:
            addr = str(info[4][0])
            resolved_ip = _parse_ip(addr)
            if resolved_ip is not None and _is_private_or_reserved_ip(resolved_ip):
                raise ValueError(f"出站域名 {host} 解析到受限内网地址 {addr}，已拦截。")

    return cleaned
