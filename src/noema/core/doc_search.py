"""Lightweight Markdown glossary and business policy retrieval without external vector DB."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from noema.core.models import FrozenModel
from noema.core.retrieval import TextRetriever, _cosine, _tokenize


class DocChunk(FrozenModel):
    """Single Markdown section indexed for glossary/policy citations."""

    source: str
    heading: str
    content: str


class DocSearchResult(FrozenModel):
    """Ranked search hit returned with similarity score."""

    chunk: DocChunk
    score: float = Field(ge=0.0)


def _split_markdown(text: str, source: str) -> list[DocChunk]:
    chunks: list[DocChunk] = []
    heading = "Overview"
    buf: list[str] = []

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            body = "\n".join(buf).strip()
            if body:
                chunks.append(DocChunk(source=source, heading=heading, content=body))
            heading = stripped.lstrip("#").strip() or heading
            buf = []
        else:
            buf.append(line)

    tail = "\n".join(buf).strip()
    if tail:
        chunks.append(DocChunk(source=source, heading=heading, content=tail))
    return chunks


class MarkdownDocIndex:
    """In-memory semantic/keyword index over business glossary and policy Markdown files."""

    def __init__(
        self,
        chunks: list[DocChunk] | tuple[DocChunk, ...] = (),
        *,
        retriever: TextRetriever | None = None,
    ) -> None:
        self.chunks = tuple(chunks)
        self.retriever = retriever

    @classmethod
    def from_files(
        cls,
        paths: list[Path] | tuple[Path, ...],
        *,
        retriever: TextRetriever | None = None,
    ) -> MarkdownDocIndex:
        chunks: list[DocChunk] = []
        for path in paths:
            if path.exists() and path.is_file():
                chunks.extend(_split_markdown(path.read_text(encoding="utf-8"), path.name))
        return cls(chunks=chunks, retriever=retriever)

    @classmethod
    def from_texts(
        cls,
        items: list[tuple[str, str]],
        *,
        retriever: TextRetriever | None = None,
    ) -> MarkdownDocIndex:
        """Build an index directly from in-memory (source_name, markdown_text) pairs."""
        chunks: list[DocChunk] = []
        for source, text in items:
            if text.strip():
                chunks.extend(_split_markdown(text, source))
        return cls(chunks=chunks, retriever=retriever)

    def search(self, query: str, *, top_k: int = 2) -> list[DocSearchResult]:
        """Return top_k matching Markdown sections sorted by relevance."""
        if not self.chunks or not query.strip() or top_k <= 0:
            return []
        if self.retriever is not None:
            corpus = [(str(idx), f"{c.heading} {c.content}") for idx, c in enumerate(self.chunks)]
            hits = self.retriever.rank(query, corpus, top_k=top_k)
            return [
                DocSearchResult(chunk=self.chunks[int(h.item_id)], score=round(h.score, 4))
                for h in hits
                if h.score > 0.0
            ]
        q_vec = _tokenize(query)
        scored: list[tuple[float, int, DocChunk]] = []
        for idx, chunk in enumerate(self.chunks):
            doc_vec = _tokenize(f"{chunk.heading} {chunk.content}")
            score = _cosine(q_vec, doc_vec)
            if score > 0.0:
                scored.append((score, idx, chunk))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [
            DocSearchResult(chunk=chunk, score=round(score, 4))
            for score, _, chunk in scored[:top_k]
        ]
