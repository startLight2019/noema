"""Tiered sandbox execution enforcing network-less read-only containers in production."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import Field

from noema.core.models import FrozenModel


class SandboxPolicy(FrozenModel):
    """Runtime isolation policy separating production container enforcement from dev mode."""

    env: Literal["production", "development"] = "production"
    allow_local_dev: bool = False
    docker_image: str = "noema-sandbox:local"
    timeout_seconds: int = Field(default=15, ge=1, le=120)
    memory_limit: str = "512m"


class SandboxResult(FrozenModel):
    """Structured result emitted by sandboxed Python analysis execution."""

    ok: bool
    mode: Literal["docker", "local_dev"]
    output: dict[str, Any] = Field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    warning: str = ""


def _prepare_workspace(
    workdir: Path,
    code: str,
    snapshot_rows: Sequence[Mapping[str, Any]],
) -> tuple[Path, Path, Path]:
    input_dir = workdir / "input"
    output_dir = workdir / "output"
    input_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "snapshot.json").write_text(
        json.dumps(list(snapshot_rows), ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    script_path = workdir / "run_analysis.py"
    script_path.write_text(code, encoding="utf-8")
    return input_dir, output_dir, script_path


def _read_output(output_dir: Path) -> dict[str, Any]:
    out_file = output_dir / "result.json"
    if not out_file.exists():
        return {}
    data = json.loads(out_file.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {"value": data}


def run_analysis_code(
    code: str,
    snapshot_rows: Sequence[Mapping[str, Any]],
    policy: SandboxPolicy | None = None,
) -> SandboxResult:
    """Execute generated analysis code against locked snapshot rows under SandboxPolicy."""
    active_policy = policy or SandboxPolicy()

    if active_policy.env == "production":
        docker_bin = shutil.which("docker") or shutil.which("podman")
        if not docker_bin:
            raise RuntimeError(
                "Production sandbox requires Docker or Podman; host fallback is forbidden."
            )
        with tempfile.TemporaryDirectory(prefix="noema-sandbox-") as tmp:
            workdir = Path(tmp)
            input_dir, output_dir, script_path = _prepare_workspace(workdir, code, snapshot_rows)
            cmd = [
                docker_bin,
                "run",
                "--rm",
                "--network=none",
                "--read-only",
                f"--memory={active_policy.memory_limit}",
                "--cpus=1",
                "--pids-limit=64",
                "-v",
                f"{input_dir}:/workspace/input:ro",
                "-v",
                f"{script_path}:/workspace/run_analysis.py:ro",
                "-v",
                f"{output_dir}:/workspace/output:rw",
                "-w",
                "/workspace",
                active_policy.docker_image,
                "python",
                "/workspace/run_analysis.py",
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=active_policy.timeout_seconds,
                check=False,
            )
            return SandboxResult(
                ok=proc.returncode == 0,
                mode="docker",
                output=_read_output(output_dir) if proc.returncode == 0 else {},
                stdout=proc.stdout,
                stderr=proc.stderr,
            )

    if not active_policy.allow_local_dev:
        raise RuntimeError(
            "Local development sandbox requires allow_local_dev=True in SandboxPolicy."
        )

    with tempfile.TemporaryDirectory(prefix="noema-dev-sandbox-") as tmp:
        workdir = Path(tmp)
        _, output_dir, script_path = _prepare_workspace(workdir, code, snapshot_rows)
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=active_policy.timeout_seconds,
            check=False,
        )
        return SandboxResult(
            ok=proc.returncode == 0,
            mode="local_dev",
            output=_read_output(output_dir) if proc.returncode == 0 else {},
            stdout=proc.stdout,
            stderr=proc.stderr,
            warning="Executed in local development subprocess (not container-isolated).",
        )
