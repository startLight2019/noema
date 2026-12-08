"""Prometheus metrics rendering and data freshness probe."""

from __future__ import annotations

import pathlib
from pathlib import Path

from noema.api.freshness import FreshnessCache
from noema.api.metrics import Metrics
from noema.core import load_semantic_domain
from noema.core.models import UserContext
from noema.server import SqliteDemoAdapter

_ROOT = Path(__file__).resolve().parents[1]
_DEMO = _ROOT / "examples" / "demo" / "sales_domain.yaml"
_FRESH_DB = pathlib.Path("/tmp/noema_freshness.db")


def test_metrics_counters_and_label_escaping() -> None:
    m = Metrics()
    m.inc("noema_queries_total", {"track": "stream"})
    m.inc("noema_queries_total", {"track": "stream"})
    m.inc("noema_queries_total", {"track": "contract"})
    m.observe_duration("stream", 0.5)
    text = m.render()
    assert 'noema_queries_total{track="stream"} 2' in text
    assert 'noema_queries_total{track="contract"} 1' in text
    assert 'noema_query_duration_seconds_sum{route="stream"} 0.5' in text
    assert 'noema_query_duration_seconds_count{route="stream"} 1' in text
    assert "noema_uptime_seconds" in text


def test_metrics_quote_injection_escaped() -> None:
    # 标签值中的引号会被 Mattermost 替换为下划线，保证 exposition 格式合法
    m = Metrics()
    m.inc("x_total", {"user": 'inj"ect'})
    assert 'user="inj_ect"' in m.render()


def test_metrics_render_is_deterministic_sorted() -> None:
    m = Metrics()
    m.inc("b_total")
    m.inc("a_total")
    body = [
        line
        for line in m.render().splitlines()
        if "total" in line and not line.startswith("#") and "uptime" not in line
    ]
    assert body == [line for line in sorted(body)]


def test_freshness_probe_via_governed_gateway() -> None:
    domain = load_semantic_domain(_DEMO)
    adapter = SqliteDemoAdapter(_FRESH_DB)
    cache = FreshnessCache(ttl_seconds=0)
    results = cache.get_or_probe(domain, UserContext(user_id="tester"), adapter.dialect, adapter)
    assert len(results) == 1
    entry = results[0]
    assert entry["dataset"] == "sales_order"
    assert entry["latest_ts"] is not None
    assert str(entry["latest_ts"]).startswith("2026-")


def test_freshness_cache_ttl() -> None:
    domain = load_semantic_domain(_DEMO)
    adapter = SqliteDemoAdapter(_FRESH_DB)
    cache = FreshnessCache(ttl_seconds=300)
    user = UserContext(user_id="tester")
    first = cache.get_or_probe(domain, user, adapter.dialect, adapter)
    first[0]["latest_ts"] = "cached-marker"
    second = cache.get_or_probe(domain, user, adapter.dialect, adapter)
    assert second[0]["latest_ts"] == "cached-marker"


def teardown_module(_module) -> None:
    _FRESH_DB.unlink(missing_ok=True)
