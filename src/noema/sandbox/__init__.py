"""Tiered Python analysis sandbox (strict Docker in prod, opt-in subprocess in dev)."""

from noema.sandbox.runner import SandboxPolicy, SandboxResult, run_analysis_code

__all__ = ["SandboxPolicy", "SandboxResult", "run_analysis_code"]
