"""M1: Persistent Long-Term Memory Engine (fact extraction, pinning, TF-IDF recall)."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .db import AVSAIDatabase

_STOP = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "be", "to", "of", "and", "or",
        "in", "on", "for", "with", "at", "by", "from", "as", "it", "that", "this",
        "my", "me", "i", "am", "we", "you", "your", "please", "always", "remember",
    }
)
_TOK_RE = re.compile(r"[a-z0-9_]+")

_EXPLICIT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("instruction", re.compile(r"(?:^|\.\s*)(?:please\s+)?remember\s+(?:that\s+)?([^.!?\n]{8,180})", re.IGNORECASE)),
    ("preference", re.compile(r"\bi\s+(?:always\s+)?prefer\s+([^.!?\n]{5,140})", re.IGNORECASE)),
    ("profile", re.compile(r"\bmy\s+(role|city|stack|company|goal|name|target\s+role)\s+is\s+([^.!?\n]{2,100})", re.IGNORECASE)),
    ("working_on", re.compile(r"\bi\s+am\s+(?:currently\s+)?(?:building|working\s+on)\s+([^.!?\n]{5,140})", re.IGNORECASE)),
]


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOK_RE.findall(text.lower()) if t not in _STOP and len(t) > 1]


def extract_candidate_memories(user_message: str) -> list[dict[str, str]]:
    """Detect explicit user facts, preferences, and instructions worth persisting."""
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    for category, pat in _EXPLICIT_PATTERNS:
        for m in pat.finditer(user_message):
            if category == "profile":
                fact = f"User {m.group(1).strip().lower()} is {m.group(2).strip()}."
            elif category == "preference":
                fact = f"User prefers {m.group(1).strip()}."
            elif category == "working_on":
                fact = f"User is currently working on {m.group(1).strip()}."
            else:
                fact = m.group(1).strip()
                if not fact.endswith("."):
                    fact += "."
            key = fact.lower()
            if len(fact) >= 10 and key not in seen:
                seen.add(key)
                found.append({"category": category, "content": fact})
    return found


class MemoryManager:
    """SQLite-backed long-term memory with automatic extraction and TF-IDF recall."""

    def __init__(self, db: AVSAIDatabase) -> None:
        self.db = db

    def auto_capture(self, user_message: str, conversation_id: str | None = None) -> list[dict[str, Any]]:
        """Persist any newly detected explicit user facts/preferences (deduped)."""
        existing_lower = {m["content"].lower() for m in self.db.list_memories()}
        saved: list[dict[str, Any]] = []
        for cand in extract_candidate_memories(user_message):
            if cand["content"].lower() in existing_lower:
                continue
            saved.append(
                self.db.add_memory(
                    content=cand["content"],
                    category=cand["category"],
                    source_conv_id=conversation_id,
                    pinned=cand["category"] in {"instruction", "profile"},
                )
            )
            existing_lower.add(cand["content"].lower())
        return saved

    def recall(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Return pinned memories plus semantically closest memories via TF-IDF cosine."""
        all_mems = self.db.list_memories()
        if not all_mems:
            return []

        pinned = [m for m in all_mems if m["pinned"]]
        unpinned = [m for m in all_mems if not m["pinned"]]

        q_toks = _tokenize(query)
        scored_unpinned: list[tuple[float, dict[str, Any]]] = []
        if q_toks and unpinned:
            docs_toks = [_tokenize(m["content"]) for m in unpinned]
            df: Counter[str] = Counter()
            for toks in docs_toks:
                for t in set(toks):
                    df[t] += 1
            n = len(unpinned)
            idf = {t: math.log((n + 1) / (f + 1)) + 1.0 for t, f in df.items()}

            def _vec(toks: list[str]) -> dict[str, float]:
                cnt = Counter(toks)
                raw = {t: c * idf.get(t, 0.0) for t, c in cnt.items() if t in idf}
                norm = math.sqrt(sum(v * v for v in raw.values())) or 1.0
                return {t: v / norm for t, v in raw.items()}

            qv = _vec(q_toks)
            for mem, toks in zip(unpinned, docs_toks):
                dv = _vec(toks)
                score = sum(val * dv.get(k, 0.0) for k, val in qv.items())
                if score > 0.0:
                    scored_unpinned.append((score, mem))
            scored_unpinned.sort(key=lambda x: x[0], reverse=True)

        chosen = list(pinned[:top_k])
        remaining = max(0, top_k - len(chosen))
        for _score, mem in scored_unpinned[:remaining]:
            chosen.append(mem)
        return chosen
