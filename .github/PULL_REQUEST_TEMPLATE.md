## Summary

<!-- Describe what this PR changes and why. Reference any related issue. -->

## Architectural & Guardrails Checklist

- [ ] Every modified/added `.py` file under `src/noema/` is `<= 300` lines.
- [ ] `src/noema/core/` contains zero imports from LLM SDKs, Web frameworks, or `noema.agent`.
- [ ] All business data queries compile through `src/noema/core/compiler.py` with RLS & allowlist checks.
- [ ] No real secrets, proprietary schemas, internal endpoints, or local paths are included.

## Verification Run Locally

- [ ] `uv run python -m pytest -v`
- [ ] `uv run python eval/harness.py --mode deterministic`
- [ ] `uv run ruff check src tests scripts eval`
- [ ] `uv run python scripts/check_guardrails.py`
- [ ] `cd web && npm run build` (if `web/` was modified)
