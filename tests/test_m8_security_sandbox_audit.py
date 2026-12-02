"""Tests for M8: HS256 JWT production auth, AuditSink & XLSX export, and sandbox API."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from noema.adapters.auth_jwt import CompositeAuthProvider, decode_hs256_jwt, encode_hs256_jwt
from noema.adapters.storage.audit_store import SqliteAuditStore
from noema.adapters.storage.auth_store import SqliteRoleAuthStore
from noema.agent.demo_llm import RuleBasedDemoLlm
from noema.agent.orchestrator import NoemaOrchestrator
from noema.api.app import create_app
from noema.core.errors import PermissionDeniedError
from noema.core.semantic import load_semantic_domain
from noema.server import SqliteDemoAdapter


def test_jwt_production_auth_rejects_forged_headers_and_enforces_claims(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    role_store = SqliteRoleAuthStore(str(tmp_path / "roles.db"), domain=domain)
    secret = "unit-test-super-secret-jwt-key-32b"
    auth = CompositeAuthProvider(role_store, auth_mode="jwt", jwt_secret=secret)

    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        auth_provider=auth,
        role_store=role_store,
        auth_mode="jwt",
    )
    client = TestClient(app)

    # Forged x-user-role header without Bearer token must be rejected in jwt mode
    forged = client.post(
        "/api/v1/query/contract",
        headers={"x-user-role": "ADMIN"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert forged.status_code == 403

    # Expired token must fail
    expired_tok = encode_hs256_jwt({"sub": "alice", "roles": ["ADMIN"]}, secret, exp_seconds=-10)
    with pytest.raises(PermissionDeniedError):
        decode_hs256_jwt(expired_tok, secret)

    # Valid REGIONAL_ANALYST JWT enforces RLS on 华东
    analyst_tok = encode_hs256_jwt({"sub": "alice", "roles": ["REGIONAL_ANALYST"]}, secret)
    res = client.post(
        "/api/v1/query/contract",
        headers={"Authorization": f"Bearer {analyst_tok}", "x-user-role": "ADMIN"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert res.status_code == 200
    assert [r["region"] for r in res.json()["rows"]] == ["华东"]
    assert client.get("/health").json()["auth_mode"] == "jwt"


def test_audit_store_captures_queries_exports_and_renders_xlsx(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    audit_store = SqliteAuditStore(str(tmp_path / "audit.db"))
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
        audit_store=audit_store,
    )
    client = TestClient(app)

    r1 = client.post(
        "/api/v1/query/contract",
        headers={"x-user-role": "REGIONAL_ANALYST", "x-user-id": "bob"},
        json={"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
    )
    assert r1.status_code == 200

    r2 = client.post(
        "/api/v1/export/xlsx",
        headers={"x-user-role": "ADMIN", "x-user-id": "bob"},
        json={"title": "audit_test", "columns": ["region", "gmv"], "rows": [{"region": "华东", "gmv": 100}]},
    )
    assert r2.status_code == 200

    logs = client.get("/api/v1/audit/logs?action=contract_direct").json()
    assert len(logs) == 1
    assert logs[0]["user_id"] == "bob"
    assert "REGIONAL_ANALYST" in logs[0]["roles"]
    assert "华东" in logs[0]["row_policies"]

    exp = client.get("/api/v1/audit/export")
    assert exp.status_code == 200
    wb = load_workbook(BytesIO(exp.content))
    assert wb.worksheets[0].max_row >= 3


def test_sandbox_endpoint_enforces_production_fail_closed_and_runs_in_dev(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[1]
    domain = load_semantic_domain(root / "examples" / "demo" / "sales_domain.yaml")
    app = create_app(
        orchestrator=NoemaOrchestrator(llm=RuleBasedDemoLlm()),
        domain=domain,
        adapter=SqliteDemoAdapter(tmp_path / "demo.db"),
    )
    client = TestClient(app)

    code = (
        "import json\n"
        "from pathlib import Path\n"
        "rows = json.loads(Path('input/snapshot.json').read_text())\n"
        "total = round(sum(float(r['gmv']) for r in rows), 2)\n"
        "Path('output/result.json').write_text(json.dumps({'totals': {'total_gmv': total}, 'rows': rows}))\n"
    )
    payload = {
        "contract": {"dataset": "sales_order", "metrics": ["gmv"], "dimensions": ["region"]},
        "code": code,
        "claims": [{"kind": "sum_equals", "row_field": "gmv", "total_key": "total_gmv"}],
    }

    # In production mode without docker binary, fail closed cleanly (never silent fallback)
    monkeypatch.setenv("NOEMA_SANDBOX_ENV", "production")
    monkeypatch.setattr("shutil.which", lambda _name: None)
    prod_res = client.post("/api/v1/analysis/sandbox", json=payload)
    assert prod_res.status_code == 503

    # In explicit local development sandbox mode, runs calculation & claim verification
    monkeypatch.setenv("NOEMA_SANDBOX_ENV", "development")
    monkeypatch.setenv("NOEMA_SANDBOX_ALLOW_LOCAL_DEV", "true")
    dev_res = client.post("/api/v1/analysis/sandbox", json=payload)
    assert dev_res.status_code == 200, dev_res.text
    body = dev_res.json()
    assert body["sandbox"]["ok"] is True
    assert body["sandbox"]["mode"] == "local_dev"
    assert body["verification"]["passed"] is True
