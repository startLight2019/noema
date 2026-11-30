"""Trusted parameterized assets and golden examples retrieval without external vector DB."""

from __future__ import annotations

import math
import re
from collections import Counter

from pydantic import Field

from noema.core.models import FrozenModel, QueryContract

_ASCII_WORD_RE = re.compile(r"[a-z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")


class TrustedAsset(FrozenModel):
    """Curated, zero-hallucination question pattern bound directly to a QueryContract."""

    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    trigger_phrases: tuple[str, ...] = Field(min_length=1)
    contract: QueryContract
    description: str = ""


class GoldenExample(FrozenModel):
    """Verified question -> QueryContract pair used as few-shot RAG context."""

    question: str = Field(min_length=1)
    contract: QueryContract
    note: str = ""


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


class InMemoryKnowledgeStore:
    """Lightweight deterministic matcher for TrustedAssets and GoldenExamples."""

    def __init__(
        self,
        *,
        trusted_assets: list[TrustedAsset] | tuple[TrustedAsset, ...] = (),
        golden_examples: list[GoldenExample] | tuple[GoldenExample, ...] = (),
    ) -> None:
        self.trusted_assets = tuple(trusted_assets)
        self.golden_examples = tuple(golden_examples)

    def match_trusted_asset(
        self,
        question: str,
        *,
        threshold: float = 0.80,
    ) -> TrustedAsset | None:
        """Return the highest-scoring TrustedAsset if similarity meets threshold."""
        normalized = question.strip().lower()
        q_vec = _tokenize(question)
        best_asset: TrustedAsset | None = None
        best_score = 0.0

        for asset in self.trusted_assets:
            for phrase in asset.trigger_phrases:
                if phrase.strip().lower() == normalized:
                    return asset
                score = _cosine(q_vec, _tokenize(phrase))
                if score > best_score:
                    best_score = score
                    best_asset = asset

        return best_asset if best_score >= threshold else None

    def retrieve_examples(self, question: str, *, top_k: int = 3) -> list[GoldenExample]:
        """Return up to top_k most relevant GoldenExamples sorted by cosine similarity."""
        if not self.golden_examples or top_k <= 0:
            return []
        q_vec = _tokenize(question)
        scored = [
            (_cosine(q_vec, _tokenize(ex.question)), idx, ex)
            for idx, ex in enumerate(self.golden_examples)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [ex for score, _, ex in scored[:top_k] if score > 0.0]
