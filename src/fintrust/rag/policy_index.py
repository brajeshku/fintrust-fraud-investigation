"""Policy RAG: markdown policy loader, section chunker, embeddings and vector search with abstention.

Embeddings use a deterministic hashed bag-of-words/bigram model (no network, reproducible scores),
behind the `Embedder` protocol so a hosted embedding model can be plugged in.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from fintrust.config import get_settings
from fintrust.domain.schemas import PolicyCitation, PolicyRetrieval

_STOP = set(
    [
        "a",
        "an",
        "the",
        "of",
        "to",
        "and",
        "or",
        "for",
        "in",
        "on",
        "at",
        "by",
        "with",
        "from",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "this",
        "that",
        "these",
        "those",
        "it",
        "its",
        "as",
        "any",
        "must",
        "may",
        "should",
        "not",
        "no",
        "only",
        "where",
        "which",
        "who",
        "when",
        "than",
        "such",
        "into",
        "under",
        "within",
        "their",
        "there",
    ]
)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-]+")


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class Embedder(Protocol):
    def embed(self, text: str) -> list[float]: ...


class HashingEmbedder:
    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _bucket(self, tok: str) -> int:
        return int(hashlib.md5(tok.encode(), usedforsecurity=False).hexdigest(), 16) % self.dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = tokenize(text)
        feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
        for f in feats:
            vec[self._bucket(f)] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]


@dataclass(frozen=True)
class Chunk:
    document_id: str
    title: str
    version: str
    section: str
    chunk_id: str
    text: str


def _parse_front_matter(raw: str) -> tuple[dict[str, str], str]:
    meta: dict[str, str] = {}
    if raw.startswith("---"):
        _, fm, body = raw.split("---", 2)
        for line in fm.strip().splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip().strip('"')
        return meta, body
    return meta, raw


def load_chunks(policies_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(policies_dir.glob("*.md")):
        meta, body = _parse_front_matter(path.read_text(encoding="utf-8"))
        for i, sec in enumerate(re.split(r"^## ", body, flags=re.M)[1:], start=1):
            heading, _, text = sec.partition("\n")
            chunks.append(
                Chunk(
                    document_id=meta["document_id"],
                    title=meta["title"],
                    version=meta["version"],
                    section=heading.strip(),
                    chunk_id=f"{meta['document_id']}#c{i:02d}",
                    text=" ".join(text.split()),
                )
            )
    return chunks


class PolicyIndex:
    def __init__(self, chunks: list[Chunk], embedder: Embedder | None = None) -> None:
        self.embedder = embedder or HashingEmbedder()
        self.chunks = chunks
        self.vectors = [self.embedder.embed(f"{c.title} {c.section} {c.text}") for c in chunks]

    def search(self, query: str, top_k: int, min_score: float) -> PolicyRetrieval:
        q = self.embedder.embed(query)
        scored = sorted(
            ((sum(a * b for a, b in zip(q, v, strict=True)), c) for v, c in zip(self.vectors, self.chunks, strict=True)),
            key=lambda x: (-x[0], x[1].chunk_id),
        )
        hits = [(s, c) for s, c in scored[:top_k] if s >= min_score]
        if not hits:
            best = scored[0][0] if scored else 0.0
            return PolicyRetrieval(
                query=query,
                abstained=True,
                abstention_reason=f"No policy passage met the relevance threshold ({best:.3f} < {min_score}).",
            )
        return PolicyRetrieval(
            query=query,
            abstained=False,
            citations=[
                PolicyCitation(
                    document_id=c.document_id,
                    title=c.title,
                    version=c.version,
                    section=c.section,
                    chunk_id=c.chunk_id,
                    score=round(s, 4),
                    passage=c.text,
                )
                for s, c in hits
            ],
        )


@lru_cache
def get_policy_index() -> PolicyIndex:
    return PolicyIndex(load_chunks(get_settings().policies_dir))
