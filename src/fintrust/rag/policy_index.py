"""Policy RAG: markdown policy loader, section chunker, embeddings, hybrid retrieval and abstention.

Retrieval modes (``FINTRUST_RAG_MODE``):

* ``semantic`` (default) - dense sentence embeddings (BAAI/bge-small-en-v1.5 via fastembed/ONNX; runs
  locally, no API key) in an in-memory normalised vector index; cosine similarity ranking.
* ``hybrid`` - dense ranking fused with BM25 lexical ranking (reciprocal-rank fusion).
* ``lexical`` - deterministic hashed bag-of-words/bigram vectors (no model download).

In ``semantic``/``hybrid`` mode the cite-or-abstain gate uses the dense cosine score, calibrated on
``data/eval/policy_queries.json`` (see ``scripts/evaluate_rag.py`` and docs/RAG_EVALUATION.md).

If the embedding model cannot be loaded the index degrades to lexical retrieval and reports
``retrieval_method="lexical-fallback"`` so the analyst can see it. Policy chunks that contain
instruction-override text are quarantined at load time and never retrieved.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from fintrust.config import get_settings
from fintrust.domain.schemas import PolicyCitation, PolicyRetrieval
from fintrust.security.guardrails import detect_instruction_override

log = logging.getLogger(__name__)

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
BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _normalise(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class HashingEmbedder:
    """Deterministic lexical embedder (feature hashing of unigrams + bigrams)."""

    name = "hashing-bow-1024"

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _bucket(self, tok: str) -> int:
        return int(hashlib.md5(tok.encode(), usedforsecurity=False).hexdigest(), 16) % self.dim

    def embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = tokenize(text)
        for f in toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]:
            vec[self._bucket(f)] += 1.0
        return _normalise(vec)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed(text)


class SemanticEmbedder:
    """Dense sentence embeddings from a local ONNX model (fastembed). Normalised; cosine = dot product."""

    def __init__(self, model_name: str, cache_dir: str | None = None) -> None:
        from fastembed import TextEmbedding  # optional heavy dependency, imported lazily

        self.name = model_name
        self._model = TextEmbedding(model_name, cache_dir=cache_dir)
        self._prefix = BGE_QUERY_PREFIX if "bge" in model_name.lower() else ""

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [_normalise([float(x) for x in v]) for v in self._model.embed(list(texts))]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([self._prefix + text])[0]


class BM25:
    def __init__(self, docs: Sequence[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(d)) for d in docs]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 0.0
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out = []
        for d, ln in zip(self.docs, self.lens, strict=True):
            s = 0.0
            for t in q:
                tf = d.get(t, 0)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * ln / (self.avg or 1)))
            out.append(s)
        return out


@dataclass(frozen=True)
class Chunk:
    document_id: str
    title: str
    version: str
    section: str
    chunk_id: str
    text: str

    @property
    def indexed_text(self) -> str:
        return f"{self.title} {self.section} {self.text}"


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


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _ranks(scores: list[float]) -> list[int]:
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    r = [0] * len(scores)
    for rank, i in enumerate(order, start=1):
        r[i] = rank
    return r


class PolicyIndex:
    RRF_K = 60

    def __init__(
        self,
        chunks: list[Chunk],
        embedder: Embedder | None = None,
        mode: str = "lexical",
        min_score: float | None = None,
    ) -> None:
        self.quarantined = [c for c in chunks if detect_instruction_override(c.indexed_text)]
        for c in self.quarantined:
            log.warning("Quarantined policy chunk %s: contains instruction-override text", c.chunk_id)
        bad = {c.chunk_id for c in self.quarantined}
        self.chunks = [c for c in chunks if c.chunk_id not in bad]
        self.mode = mode if embedder is not None or mode == "lexical" else "lexical"
        self.embedder: Embedder = embedder or HashingEmbedder()
        self.method = self.mode if self.mode == "lexical" else f"{self.mode}:{self.embedder.name}"
        s = get_settings()
        self.min_score = min_score if min_score is not None else (s.rag_min_score if self.mode == "lexical" else s.rag_semantic_min_score)
        texts = [c.indexed_text for c in self.chunks]
        self.vectors = self.embedder.embed_documents(texts)
        self.bm25 = BM25(texts)

    def _score(self, query: str) -> list[tuple[float, float, Chunk]]:
        """Returns (rank_key, relevance_score, chunk) sorted best-first."""
        q = self.embedder.embed_query(query)
        rel = [_dot(q, v) for v in self.vectors]
        if self.mode == "hybrid":
            dr, lr = _ranks(rel), _ranks(self.bm25.scores(query))
            key = [1 / (self.RRF_K + a) + 1 / (self.RRF_K + b) for a, b in zip(dr, lr, strict=True)]
        else:
            key = rel
        rows = list(zip(key, rel, self.chunks, strict=True))
        return sorted(rows, key=lambda x: (-x[0], x[2].chunk_id))

    def search(self, query: str, top_k: int, min_score: float | None = None) -> PolicyRetrieval:
        threshold = self.min_score if min_score is None else min_score
        scored = self._score(query)
        hits = [(s, c) for _, s, c in scored[:top_k] if s >= threshold]
        if not hits:
            best = max((s for _, s, _ in scored), default=0.0)
            return PolicyRetrieval(
                query=query,
                abstained=True,
                retrieval_method=self.method,
                abstention_reason=f"No policy passage met the relevance threshold ({best:.3f} < {threshold}).",
            )
        return PolicyRetrieval(
            query=query,
            abstained=False,
            retrieval_method=self.method,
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


def build_policy_index(policies_dir: Path | None = None, mode: str | None = None) -> PolicyIndex:
    s = get_settings()
    mode = mode or s.rag_mode
    chunks = load_chunks(policies_dir or s.policies_dir)
    if mode == "lexical":
        return PolicyIndex(chunks, mode="lexical")
    try:
        emb: Embedder = SemanticEmbedder(s.embedding_model, str(s.embedding_cache_dir))
    except Exception as exc:  # model unavailable (offline / missing dependency): degrade visibly
        log.warning("Semantic embedder unavailable (%s); falling back to lexical retrieval", type(exc).__name__)
        idx = PolicyIndex(chunks, mode="lexical")
        idx.method = "lexical-fallback"
        return idx
    return PolicyIndex(chunks, embedder=emb, mode=mode)


@lru_cache
def get_policy_index() -> PolicyIndex:
    return build_policy_index()
