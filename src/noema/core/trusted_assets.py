"""Trusted parameterized assets and golden examples retrieval without external vector DB."""

from __future__ import annotations

from pydantic import Field

from noema.core.models import FrozenModel, QueryContract
from noema.core.retrieval import TextRetriever, _cosine, _tokenize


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


class InMemoryKnowledgeStore:
    """Lightweight matcher for TrustedAssets and GoldenExamples with optional retriever."""

    def __init__(
        self,
        *,
        trusted_assets: list[TrustedAsset] | tuple[TrustedAsset, ...] = (),
        golden_examples: list[GoldenExample] | tuple[GoldenExample, ...] = (),
        retriever: TextRetriever | None = None,
    ) -> None:
        self.trusted_assets = tuple(trusted_assets)
        self.golden_examples = tuple(golden_examples)
        self.retriever = retriever

    def match_trusted_asset(
        self,
        question: str,
        *,
        threshold: float = 0.80,
    ) -> TrustedAsset | None:
        """Return the highest-scoring TrustedAsset if similarity meets threshold."""
        normalized = question.strip().lower()
        for asset in self.trusted_assets:
            for phrase in asset.trigger_phrases:
                if phrase.strip().lower() == normalized:
                    return asset

        if self.retriever is not None and self.trusted_assets:
            corpus: list[tuple[str, str]] = []
            lookup: dict[str, TrustedAsset] = {}
            for a_idx, asset in enumerate(self.trusted_assets):
                for p_idx, phrase in enumerate(asset.trigger_phrases):
                    key = f"{a_idx}:{p_idx}"
                    corpus.append((key, phrase))
                    lookup[key] = asset
            hits = self.retriever.rank(question, corpus, top_k=1)
            if hits and hits[0].score >= threshold:
                return lookup.get(hits[0].item_id)
            return None

        q_vec = _tokenize(question)
        best_asset: TrustedAsset | None = None
        best_score = 0.0
        for asset in self.trusted_assets:
            for phrase in asset.trigger_phrases:
                score = _cosine(q_vec, _tokenize(phrase))
                if score > best_score:
                    best_score = score
                    best_asset = asset

        return best_asset if best_score >= threshold else None

    def retrieve_examples(self, question: str, *, top_k: int = 3) -> list[GoldenExample]:
        """Return up to top_k most relevant GoldenExamples sorted by similarity."""
        if not self.golden_examples or top_k <= 0:
            return []
        if self.retriever is not None:
            corpus = [(str(idx), ex.question) for idx, ex in enumerate(self.golden_examples)]
            hits = self.retriever.rank(question, corpus, top_k=top_k)
            return [self.golden_examples[int(h.item_id)] for h in hits if h.score > 0.0]

        q_vec = _tokenize(question)
        scored = [
            (_cosine(q_vec, _tokenize(ex.question)), idx, ex)
            for idx, ex in enumerate(self.golden_examples)
        ]
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [ex for score, _, ex in scored[:top_k] if score > 0.0]
