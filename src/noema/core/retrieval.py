"""Pluggable text/vector retrieval contracts and zero-dependency lexical fallback."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Protocol, runtime_checkable

from pydantic import Field

from noema.core.models import FrozenModel, SemanticDomain

_ASCII_WORD_RE = re.compile(r"[a-z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_LOGGER = logging.getLogger("noema.retrieval")

EmbedFn = Callable[[Sequence[str]], Sequence[Sequence[float]]]


class RetrievalHit(FrozenModel):
    """Single scored hit returned by a TextRetriever implementation."""

    item_id: str
    score: float = Field(ge=0.0)


@runtime_checkable
class TextRetriever(Protocol):
    """Protocol for pluggable lexical or dense embedding text retrieval."""

    def rank(
        self,
        query: str,
        corpus: Sequence[tuple[str, str]],
        *,
        top_k: int = 5,
    ) -> list[RetrievalHit]:
        """Rank (item_id, text) pairs against query and return top_k hits."""


def _tokenize(text: str) -> Counter[str]:
    lowered = text.lower().strip()
    tokens: list[str] = _ASCII_WORD_RE.findall(lowered)
    for seg in _CJK_RE.findall(lowered):
        if len(seg) == 1:
            tokens.append(seg)
        else:
            tokens.extend(seg[i : i + 2] for i in range(len(seg) - 1))
    return Counter(tokens)


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _dense_cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, dot / (norm_a * norm_b))


class LexicalCosineRetriever:
    """Zero-dependency default retriever using ASCII words and CJK bigrams."""

    def rank(
        self,
        query: str,
        corpus: Sequence[tuple[str, str]],
        *,
        top_k: int = 5,
    ) -> list[RetrievalHit]:
        if not corpus or not query.strip() or top_k <= 0:
            return []
        q_vec = _tokenize(query)
        scored: list[tuple[float, int, str]] = []
        for idx, (item_id, text) in enumerate(corpus):
            score = _cosine(q_vec, _tokenize(text))
            if score > 0.0:
                scored.append((score, idx, item_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [RetrievalHit(item_id=item_id, score=score) for score, _, item_id in scored[:top_k]]


class EmbeddingRetriever:
    """Dense embedding retriever with in-memory vector cache and lexical fallback."""

    def __init__(self, embed_fn: EmbedFn, *, lexical_weight: float = 0.0) -> None:
        self._embed_fn = embed_fn
        self._lexical_weight = max(0.0, min(1.0, lexical_weight))
        self._cache: dict[str, tuple[float, ...]] = {}
        self._fallback = LexicalCosineRetriever()

    def _embed_texts(self, texts: Sequence[str]) -> list[tuple[float, ...]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._cache]
        if missing:
            vectors = self._embed_fn(missing)
            if len(vectors) != len(missing):
                raise ValueError("Embedding backend returned mismatched vector count.")
            for txt, vec in zip(missing, vectors, strict=True):
                self._cache[txt] = tuple(float(v) for v in vec)
        return [self._cache[t] for t in texts]

    def rank(
        self,
        query: str,
        corpus: Sequence[tuple[str, str]],
        *,
        top_k: int = 5,
    ) -> list[RetrievalHit]:
        if not corpus or not query.strip() or top_k <= 0:
            return []
        try:
            texts = [query, *(text for _, text in corpus)]
            vectors = self._embed_texts(texts)
            q_vec, doc_vecs = vectors[0], vectors[1:]
            if not q_vec:
                return self._fallback.rank(query, corpus, top_k=top_k)
        except Exception as exc:  # noqa: BLE001 - degrade safely to deterministic lexical match
            _LOGGER.warning("Embedding 检索降级至词法匹配：%s", exc)
            return self._fallback.rank(query, corpus, top_k=top_k)

        q_tok = _tokenize(query) if self._lexical_weight > 0.0 else None
        scored: list[tuple[float, int, str]] = []
        for idx, ((item_id, text), d_vec) in enumerate(zip(corpus, doc_vecs, strict=True)):
            dense = _dense_cosine(q_vec, d_vec)
            if q_tok is not None and self._lexical_weight > 0.0:
                lex = _cosine(q_tok, _tokenize(text))
                score = (1.0 - self._lexical_weight) * dense + self._lexical_weight * lex
            else:
                score = dense
            if score > 0.0:
                scored.append((score, idx, item_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [RetrievalHit(item_id=item_id, score=score) for score, _, item_id in scored[:top_k]]


def select_relevant_datasets(
    question: str,
    domain: SemanticDomain,
    retriever: TextRetriever | None = None,
    *,
    max_datasets: int = 8,
    keep_datasets: Sequence[str] = (),
) -> SemanticDomain:
    """Narrow wide SemanticDomain (>max_datasets) via schema-linking retrieval."""
    if len(domain.datasets) <= max_datasets or max_datasets <= 0:
        return domain
    active = retriever or LexicalCosineRetriever()
    corpus: list[tuple[str, str]] = []
    for ds in domain.datasets:
        metrics_txt = " ".join(f"{m.name} {m.label} {' '.join(m.aliases)}" for m in ds.metrics)
        dims_txt = " ".join(f"{d.name} {' '.join(d.aliases)}" for d in ds.dimensions)
        corpus.append((ds.name, f"{ds.name} {ds.table} {ds.description} {metrics_txt} {dims_txt}"))

    kept_set = {name for name in keep_datasets if name}
    hits = active.rank(question, corpus, top_k=max_datasets)
    chosen = kept_set | {hit.item_id for hit in hits}
    if not chosen:
        return domain.model_copy(update={"datasets": domain.datasets[:max_datasets]})
    selected = tuple(ds for ds in domain.datasets if ds.name in chosen)[: max_datasets + len(kept_set)]
    return domain.model_copy(update={"datasets": selected})
