# Security Policy

Security and deterministic data governance sit at the center of Noema's design (`QueryContract` Track A, `sqlglot` AST Track B guardrails, fail-closed JWT/OIDC verification, and prompt-injection document sanitization).

## Supported Versions

| Version | Supported |
| --- | --- |
| `0.2.x` | Yes |
| `< 0.2.0` | No (please upgrade to `v0.2.0+`) |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, discussions, or pull requests.**

Instead, please submit a private report via GitHub Security Advisories:

- **GitHub Private Advisory**: [https://github.com/startLight2019/noema/security/advisories/new](https://github.com/startLight2019/noema/security/advisories/new)

When reporting a vulnerability, please include when possible:

1. A clear description of the issue and the affected component (e.g., `compiler.py`, `auth_jwt.py`, `auth_oidc.py`, `routes_embed.py`, `doc_sanitizer.py`, or MCP server).
2. Minimal reproduction steps, crafted SQL / contract payload, or failing test case.
3. Impact assessment (RLS bypass, column mask leakage, unauthorized exploratory SQL, token privilege escalation, XSS/injection, etc.).

We aim to acknowledge reports promptly, validate the boundary root cause, and coordinate a fix before public disclosure.

## Security Hardening Checklist for Operators

For production deployments, follow [`docs/DEPLOY.md`](docs/DEPLOY.md) carefully:

- Never run production workloads in default `dev` auth mode; enable JWT (`NOEMA_JWT_SECRET`) or OIDC (`noema.auth_providers`).
- Always assign read-only database credentials for business data sources.
- Restrict `NOEMA_RATE_LIMIT_PER_MIN`, isolate `/metrics` behind an internal reverse-proxy allowlist, and run containers with `--read-only` / `--network` isolation where appropriate.
