"""Hybrid RAG engine (Okapi BM25 + Cosine TF-IDF fused via Reciprocal Rank Fusion)."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

_STOP = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "be", "to", "of", "and", "or", "in",
        "on", "for", "with", "at", "by", "from", "as", "it", "that", "this", "what", "when",
        "how", "why", "who", "do", "does", "can", "about", "my", "me", "please", "tell",
    }
)
_TOK_RE = re.compile(r"[a-z0-9_]+")


def tokenize(text: str) -> list[str]:
    return [t for t in _TOK_RE.findall(text.lower()) if t not in _STOP and len(t) > 1]


@dataclass(frozen=True)
class DocChunk:
    chunk_id: str
    doc_id: str
    filename: str
    heading: str
    start_line: int
    end_line: int
    text: str


def chunk_document(doc_id: str, filename: str, content: str, max_chars: int = 900) -> list[DocChunk]:
    lines = content.splitlines() or [content]
    chunks: list[DocChunk] = []
    heading = filename
    buf: list[str] = []
    start = 1

    def _flush(end_line: int) -> None:
        text = "\n".join(buf).strip()
        if not text:
            return
        idx = len(chunks) + 1
        chunks.append(DocChunk(f"{doc_id}::c{idx}", doc_id, filename, heading, start, end_line, text))

    for i, line in enumerate(lines, start=1):
        if line.startswith("#") and buf:
            _flush(i - 1)
            buf = []
            start = i
            heading = line.lstrip("#").strip() or filename
            continue
        if line.startswith("#"):
            heading = line.lstrip("#").strip() or filename
            continue
        buf.append(line)
        if sum(len(x) + 1 for x in buf) >= max_chars:
            _flush(i)
            buf = []
            start = i + 1
    _flush(len(lines))
    return chunks


class HybridRAGIndex:
    """In-memory BM25 + Cosine TF-IDF fused via Reciprocal Rank Fusion (k=60)."""

    def __init__(self, chunks: list[DocChunk], rrf_k: int = 60) -> None:
        self.chunks = chunks
        self.rrf_k = rrf_k
        self._tokens = [tokenize(f"{c.filename} {c.heading} {c.text}") for c in chunks]
        self._lens = [len(t) for t in self._tokens]
        self._avg = (sum(self._lens) / len(self._lens)) if self._lens else 1.0
        df: Counter[str] = Counter()
        for toks in self._tokens:
            for t in set(toks):
                df[t] += 1
        n = max(len(chunks), 1)
        self._bm25_idf = {t: math.log((n - f + 0.5) / (f + 0.5) + 1.0) for t, f in df.items()}
        self._vec_idf = {t: math.log((n + 1) / (f + 1)) + 1.0 for t, f in df.items()}
        self._tfs = [Counter(t) for t in self._tokens]
        self._vecs = [self._vec(t) for t in self._tokens]

    def _vec(self, toks: list[str]) -> dict[str, float]:
        counts = Counter(toks)
        v = {t: c * self._vec_idf.get(t, 0.0) for t, c in counts.items() if t in self._vec_idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def _bm25(self, q_toks: list[str], i: int) -> float:
        tf, dl = self._tfs[i], self._lens[i]
        s = 0.0
        for t in q_toks:
            if t not in tf:
                continue
            f = tf[t]
            s += self._bm25_idf.get(t, 0.0) * (f * 2.5) / (f + 1.5 * (0.25 + 0.75 * dl / max(self._avg, 1e-6)))
        return s

    def search(self, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        q_toks = tokenize(query)
        if not q_toks or not self.chunks:
            return []
        q_vec = self._vec(q_toks)
        bm = [(i, self._bm25(q_toks, i)) for i in range(len(self.chunks))]
        bm_rank = {i: r for r, (i, _) in enumerate([x for x in sorted(bm, key=lambda x: x[1], reverse=True) if x[1] > 0], 1)}
        bm_map = dict(bm)
        vs = [(i, sum(val * self._vecs[i].get(k, 0.0) for k, val in q_vec.items())) for i in range(len(self.chunks))]
        vs_rank = {i: r for r, (i, _) in enumerate([x for x in sorted(vs, key=lambda x: x[1], reverse=True) if x[1] > 0], 1)}
        vs_map = dict(vs)

        results: list[dict[str, Any]] = []
        for i in set(bm_rank) | set(vs_rank):
            rrf = (1.0 / (self.rrf_k + bm_rank[i]) if i in bm_rank else 0.0) + (
                1.0 / (self.rrf_k + vs_rank[i]) if i in vs_rank else 0.0
            )
            c = self.chunks[i]
            results.append(
                {
                    "chunk_id": c.chunk_id,
                    "doc_id": c.doc_id,
                    "filename": c.filename,
                    "heading": c.heading,
                    "lines": f"L{c.start_line}-L{c.end_line}",
                    "text": c.text,
                    "snippet": c.text[:220] + ("..." if len(c.text) > 220 else ""),
                    "rrf_score": round(rrf, 5),
                    "bm25_score": round(bm_map[i], 3),
                    "vector_score": round(vs_map[i], 3),
                }
            )
        results.sort(key=lambda r: r["rrf_score"], reverse=True)
        return results[:top_k]
