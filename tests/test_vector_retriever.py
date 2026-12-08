"""Tests for optional vector/embedding retriever plugins and schema-linking narrowing."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from noema.adapters import discover_plugins
from noema.adapters.vector_retriever import (
    OpenAICompatibleEmbeddingRetriever,
    build_runtime_retriever,
)
from noema.core import (
    EmbeddingRetriever,
    GoldenExample,
    InMemoryKnowledgeStore,
    MarkdownDocIndex,
    MetricDef,
    QueryContract,
    SemanticDataset,
    SemanticDomain,
    TrustedAsset,
    select_relevant_datasets,
)
from noema.core.doc_search import DocChunk

_ROOT = Path(__file__).resolve().parents[1]


def test_entry_points_register_retriever_plugins() -> None:
    plugins = discover_plugins("noema.retrievers")
    assert "lexical" in plugins
    assert "openai_embedding" in plugins


def test_embedding_retriever_semantic_recall_cache_and_fallback() -> None:
    calls = 0

    def fake_embed(texts):
        nonlocal calls
        calls += 1
        vecs = []
        for t in texts:
            if "营收" in t or "成交额" in t:
                vecs.append([1.0, 0.0])
            elif "退货" in t or "退款" in t:
                vecs.append([0.0, 1.0])
            else:
                vecs.append([0.2, 0.2])
        return vecs

    retriever = EmbeddingRetriever(fake_embed, lexical_weight=0.0)
    ex1 = GoldenExample(
        question="统计本月成交额",
        contract=QueryContract(dataset="sales_order", metrics=("gmv",)),
    )
    ex2 = GoldenExample(
        question="统计本月退款金额",
        contract=QueryContract(dataset="sales_order", metrics=("gmv",)),
    )
    asset = TrustedAsset(
        id="ta-rev",
        title="月度营收看板",
        trigger_phrases=("展示月度成交额",),
        contract=QueryContract(dataset="sales_order", metrics=("gmv",)),
    )
    store = InMemoryKnowledgeStore(
        trusted_assets=(asset,),
        golden_examples=(ex1, ex2),
        retriever=retriever,
    )

    # Zero lexical overlap ("营业收入" vs "成交额") still matches via dense embedding
    hits = store.retrieve_examples("看看营业收入（营收）情况", top_k=1)
    assert len(hits) == 1
    assert hits[0].question == "统计本月成交额"
    matched = store.match_trusted_asset("营收情况汇总", threshold=0.9)
    assert matched is not None and matched.id == "ta-rev"
    first_calls = calls

    # Cache prevents re-embedding already seen strings
    store.retrieve_examples("看看营业收入（营收）情况", top_k=1)
    assert calls == first_calls

    # Failing embedding callback degrades gracefully to lexical matching
    broken = EmbeddingRetriever(lambda _t: (_ for _ in ()).throw(RuntimeError("down")))
    doc_idx = MarkdownDocIndex(
        chunks=(DocChunk(source="g.md", heading="退货口径", content="退货率按退款订单计算"),),
        retriever=broken,
    )
    doc_hits = doc_idx.search("退货率怎么算", top_k=1)
    assert len(doc_hits) == 1
    assert doc_hits[0].chunk.heading == "退货口径"


def test_openai_compatible_embedding_retriever_with_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "text-embedding-3-small"
        data = [
            {
                "index": idx,
                "embedding": [1.0, 0.0] if ("毛利" in txt or "利润" in txt) else [0.0, 1.0],
            }
            for idx, txt in enumerate(body["input"])
        ]
        return httpx.Response(200, json={"data": data})

    ret = OpenAICompatibleEmbeddingRetriever(
        base_url="https://emb.example.com/v1",
        api_key="sk-test",
        transport=httpx.MockTransport(handler),
        lexical_weight=0.0,
    )
    hits = ret.rank("毛利表现", [("a", "利润指标说明"), ("b", "库存周转率")], top_k=1)
    assert len(hits) == 1
    assert hits[0].item_id == "a"

    # HTTP 500 falls back cleanly to lexical matching instead of crashing
    err_ret = OpenAICompatibleEmbeddingRetriever(
        base_url="https://emb.example.com/v1",
        api_key="sk-test",
        transport=httpx.MockTransport(lambda _req: httpx.Response(500, text="error")),
    )
    fb_hits = err_ret.rank("库存周转", [("a", "利润指标"), ("b", "库存周转天数")], top_k=1)
    assert fb_hits and fb_hits[0].item_id == "b"


def test_select_relevant_datasets_and_runtime_plugin_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    datasets = tuple(
        SemanticDataset(
            name=f"ds_{i}",
            datasource="pg",
            table=f"tbl_{i}",
            description=f"Dataset {i}",
            metrics=(MetricDef(name="amt", label="金额" if i != 9 else "库存金额", expression="SUM(x)"),),
        )
        for i in range(12)
    )
    wide_domain = SemanticDomain(domain="wide", datasets=datasets)
    narrowed = select_relevant_datasets(
        "查询库存金额", wide_domain, max_datasets=4, keep_datasets=("ds_0",)
    )
    names = {d.name for d in narrowed.datasets}
    assert "ds_0" in names
    assert "ds_9" in names
    assert len(narrowed.datasets) <= 5

    # Default zero-dependency behavior returns None
    monkeypatch.delenv("NOEMA_RETRIEVER_PLUGIN", raising=False)
    assert build_runtime_retriever() is None

    # Activating built-in entry_point plugin returns an active retriever
    monkeypatch.setenv("NOEMA_RETRIEVER_PLUGIN", "lexical")
    assert build_runtime_retriever() is not None
