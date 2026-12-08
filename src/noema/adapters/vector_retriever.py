"""Optional embedding-based TextRetriever plugins registered via entry_points."""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from typing import Any

import httpx

from noema.adapters.interfaces import discover_plugins
from noema.agent.llm import _should_trust_env
from noema.core.retrieval import (
    EmbeddingRetriever,
    LexicalCosineRetriever,
    RetrievalHit,
    TextRetriever,
)

_LOGGER = logging.getLogger("noema.retrieval")


class OpenAICompatibleEmbeddingRetriever:
    """TextRetriever backed by an OpenAI-compatible /v1/embeddings endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str = "text-embedding-3-small",
        timeout_seconds: float = 20.0,
        lexical_weight: float = 0.15,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self._inner = EmbeddingRetriever(self._fetch_embeddings, lexical_weight=lexical_weight)

    def _fetch_embeddings(self, texts: Sequence[str]) -> list[list[float]]:
        url = (
            self.base_url
            if self.base_url.endswith("/embeddings")
            else f"{self.base_url}/embeddings"
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict[str, Any] = {"model": self.model, "input": list(texts)}
        with httpx.Client(
            timeout=self.timeout_seconds,
            trust_env=_should_trust_env(url),
            transport=self._transport,
        ) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        items = sorted(data.get("data") or [], key=lambda item: int(item.get("index", 0)))
        return [[float(v) for v in item["embedding"]] for item in items]

    def rank(
        self,
        query: str,
        corpus: Sequence[tuple[str, str]],
        *,
        top_k: int = 5,
    ) -> list[RetrievalHit]:
        return self._inner.rank(query, corpus, top_k=top_k)


def build_lexical_retriever() -> TextRetriever:
    """Entry-point factory returning the zero-dependency lexical cosine retriever."""
    return LexicalCosineRetriever()


def build_openai_embedding_retriever() -> TextRetriever:
    """Entry-point factory building an OpenAI-compatible embedding retriever."""
    base_url = (
        os.environ.get("NOEMA_EMBEDDING_BASE_URL", "").strip()
        or os.environ.get("NOEMA_LLM_BASE_URL", "").strip()
    )
    api_key = (
        os.environ.get("NOEMA_EMBEDDING_API_KEY", "").strip()
        or os.environ.get("NOEMA_LLM_API_KEY", "").strip()
    )
    model = os.environ.get("NOEMA_EMBEDDING_MODEL", "text-embedding-3-small").strip()
    if not base_url:
        raise ValueError("启用 openai_embedding 插件需设置 NOEMA_EMBEDDING_BASE_URL 或 NOEMA_LLM_BASE_URL。")
    return OpenAICompatibleEmbeddingRetriever(base_url=base_url, api_key=api_key, model=model)


def build_runtime_retriever() -> TextRetriever | None:
    """Load optional retriever plugin via entry_points; returns None when unconfigured."""
    plugin_name = os.environ.get("NOEMA_RETRIEVER_PLUGIN", "").strip()
    if not plugin_name:
        return None
    plugins = discover_plugins("noema.retrievers")
    if plugin_name not in plugins:
        _LOGGER.warning("未找到检索插件 %s，已回退默认零依赖词法检索。", plugin_name)
        return None
    try:
        retriever = plugins[plugin_name]()
        _LOGGER.info("已挂载可选检索插件: %s", plugin_name)
        return retriever
    except Exception as exc:  # noqa: BLE001 - optional enhancer should not block boot
        _LOGGER.warning("检索插件 %s 初始化失败，已回退默认词法检索：%s", plugin_name, exc)
        return None
