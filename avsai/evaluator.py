"""M5: Automated Response Quality Evaluator & Reliability Scorer (built into every turn)."""

from __future__ import annotations

import re
from typing import Any

_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_KEY_RE = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{20,})\b")


def evaluate_response(
    answer: str,
    citations: list[dict[str, Any]],
    rag_hits: list[dict[str, Any]],
    tool_runs: list[dict[str, Any]],
    latency_ms: float,
    latency_sla_ms: float = 5000.0,
) -> dict[str, Any]:
    """Score an assistant turn deterministically across 5 production quality signals."""
    checks: dict[str, bool] = {}
    notes: list[str] = []

    # 1. PII / secret hygiene
    pii_clean = not (_EMAIL_RE.search(answer) or _PAN_RE.search(answer) or _KEY_RE.search(answer))
    checks["pii_clean"] = pii_clean
    if not pii_clean:
        notes.append("Potential unmasked email, PAN, or API key detected in output.")

    # 2. Citation coverage (when RAG docs matched)
    if rag_hits:
        cited_ok = bool(citations) and all("chunk_id" in c for c in citations)
        checks["citations_present"] = cited_ok
        if not cited_ok:
            notes.append("RAG context existed but verified citations were missing.")
    else:
        checks["citations_present"] = True

    # 3. Numeric grounding check when grounded docs were retrieved
    if rag_hits and any(h.get("vector_score", 0) >= 0.16 or h.get("bm25_score", 0) >= 1.4 for h in rag_hits):
        ctx_nums = set(_NUM_RE.findall(" ".join(h.get("text", "") for h in rag_hits)))
        ans_nums = set(_NUM_RE.findall(answer))
        # Ignore small formatting numbers (1..4) and scores printed by citation bullets
        novel = sorted(n for n in (ans_nums - ctx_nums) if len(n) >= 2)
        checks["numeric_grounded"] = len(novel) <= 4
        if len(novel) > 4:
            notes.append(f"Several numbers not found in retrieved context: {novel[:5]}")
    else:
        checks["numeric_grounded"] = True

    # 4. Non-empty substantive response
    substantial = len(answer.strip()) >= 25
    checks["substantial"] = substantial
    if not substantial:
        notes.append("Response is unusually short.")

    # 5. Latency SLA check
    sla_ok = latency_ms <= latency_sla_ms
    checks["latency_sla"] = sla_ok
    if not sla_ok:
        notes.append(f"Latency {latency_ms:.0f} ms exceeded SLA {latency_sla_ms:.0f} ms.")

    # Bonus tool health check
    if tool_runs:
        tools_ok = all(t.get("ok", False) for t in tool_runs)
        checks["tools_ok"] = tools_ok
        if not tools_ok:
            notes.append("One or more agent tool calls returned an error.")

    score = round(sum(checks.values()) / max(len(checks), 1), 3)
    grade = "A" if score >= 0.99 else "B" if score >= 0.8 else "C" if score >= 0.6 else "D"

    return {
        "score": score,
        "grade": grade,
        "checks": checks,
        "notes": notes,
    }
