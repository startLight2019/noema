# Contributing to Noema

Thank you for your interest in contributing to Noema! To keep the codebase clean, auditable, and resistant to architectural drift, all contributions must respect the guardrails defined in [`AGENTS.md`](AGENTS.md).

## Development Setup

Requirements: **Python 3.12+**, [`uv`](https://docs.astral.sh/uv/), and **Node.js 20+** (for frontend changes under `web/`).

```bash
git clone https://github.com/startLight2019/noema.git
cd noema
uv sync
```

If you modify files under `web/`, install frontend dependencies and build the bundle:

```bash
cd web && npm install && npm run build && cd ..
```

Run the local development server (zero external configuration required — defaults to the embedded SQLite sales demo):

```bash
uv run python -m noema.server
```

## Non-Negotiable Architecture Guardrails

1. **Single-File Size Cap (`<= 300` lines)**: Every `.py` file inside `src/noema/` must remain `<= 300` lines as checked by `scripts/check_guardrails.py`. Split modules cleanly by responsibility when approaching the limit.
2. **Deterministic Kernel Purity (`src/noema/core/`)**: Never import LLM SDKs (`openai`, `anthropic`), web frameworks (`fastapi`, `uvicorn`), or `noema.agent` inside `src/noema/core/`. Core compilation, RBAC/RLS injection, and claims verification must stay 100% deterministic and offline-testable.
3. **Single SQL Compilation Entrypoint**: Never construct executable business queries via string formatting or regex filters. All queries must pass through `src/noema/core/compiler.py` (Track A contract validation or Track B `sqlglot` AST inspection, table allowlist check, and RLS injection).
4. **Repository Privacy & Cleanliness**: Never commit internal database schemas, proprietary glossaries, credentials, personal directories, or local `.env` / `data/` artifacts.

## Required Pre-PR Verification

Before opening a pull request, verify every check passes locally:

```bash
uv run python -m pytest -v
uv run python eval/harness.py --mode deterministic
uv run ruff check src tests scripts eval
uv run python scripts/check_guardrails.py
```

If you changed anything inside `web/`:

```bash
cd web && npm run build
```

## Commit & Pull Request Guidelines

- Prefer [Conventional Commits](https://www.conventionalcommits.org/) (`feat(core): ...`, `fix(ui): ...`, `docs(ops): ...`).
- Reference relevant issues and include tests for new security checks, semantic rules, or adapter behaviors.
- For significant architectural changes, check [`docs/ROADMAP.md`](docs/ROADMAP.md) or open a discussion issue first.
