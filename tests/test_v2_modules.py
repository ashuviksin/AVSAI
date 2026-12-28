"""Tests for AVSAI v2.0 modules: Memory, Toolbox, Context Manager, Prompt Library, Evaluator & API."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path

import pytest

from avsai.config import Settings
from avsai.context import assemble_context
from avsai.db import AVSAIDatabase
from avsai.evaluator import evaluate_response
from avsai.memory import MemoryManager, extract_candidate_memories
from avsai.prompts import extract_variables, render_template, template_hash
from avsai.rag import HybridRAGIndex
from avsai.server import create_server
from avsai.tools import AVSAIToolbox, safe_math_eval, validate_read_only_sql


def test_memory_auto_capture_and_recall(tmp_path: Path) -> None:
    db = AVSAIDatabase(tmp_path / "m.db")
    mgr = MemoryManager(db)

    cands = extract_candidate_memories("Remember that I like typed Python. I prefer concise bullet answers. My city is Pune.")
    assert len(cands) >= 2

    saved = mgr.auto_capture("Remember that I like typed Python. My city is Pune.")
    assert len(saved) == 2
    # Deduped on repeat
    assert mgr.auto_capture("My city is Pune.") == []

    recalled = mgr.recall("Give me Python architecture advice", top_k=3)
    assert recalled


def test_toolbox_safe_math_and_sql_audit() -> None:
    assert safe_math_eval("1450 * 0.14 + 25") == 228.0
    with pytest.raises(ValueError):
        safe_math_eval("__import__('os').system('ls')")

    ok = validate_read_only_sql("SELECT city, COUNT(*) FROM orders GROUP BY city", max_rows=25)
    assert ok["valid"] is True and "LIMIT 25" in ok["sanitized_sql"]

    bad = validate_read_only_sql("SELECT * FROM orders; DROP TABLE orders;")
    assert bad["valid"] is False

    box = AVSAIToolbox()
    runs = box.plan_and_run("Compute 100 + 25 * 4", HybridRAGIndex([]), [])
    assert len(runs) == 1
    assert runs[0]["tool"] == "safe_math_eval"
    assert runs[0]["output"]["result"] == 200.0


def test_context_budget_summarizes_overflow() -> None:
    long_history = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 600} for i in range(16)]
    ctx = assemble_context(
        model="gpt-4o-mini",
        persona_prompt="You are AVSAI.",
        custom_system_prompt="",
        memories=[{"category": "preference", "content": "User prefers concise answers."}],
        rag_hits=[],
        history=long_history,
        current_user_msg={"role": "user", "content": "Summarize our progress."},
        max_history_tokens=600,
    )
    assert ctx["summary_applied"] is True
    assert ctx["compressed_turns"] > 0
    assert "Earlier Conversation Summary" in ctx["system_prompt"]
    assert 0 < ctx["budget"]["utilization_pct"] < 100


def test_prompt_templates_variables_and_hash() -> None:
    tpl = "Build a {{kind}} pipeline for {{domain}}."
    assert extract_variables(tpl) == ["kind", "domain"]
    assert render_template(tpl, {"kind": "RAG", "domain": "food-tech"}) == "Build a RAG pipeline for food-tech."
    assert len(template_hash(tpl)) == 10


def test_response_evaluator_grades() -> None:
    good = evaluate_response(
        answer="Any order exceeding 42 minutes is an SLA breach with verified provenance.",
        citations=[{"chunk_id": "sla::s1"}],
        rag_hits=[{"text": "Orders exceeding 42 minutes breach SLA.", "vector_score": 0.4, "bm25_score": 3.0}],
        tool_runs=[{"ok": True, "tool": "hybrid_rag_search"}],
        latency_ms=120.0,
    )
    assert good["grade"] == "A" and good["score"] == 1.0

    bad = evaluate_response(
        answer="Email owner@secret.com PAN ABCDE1234F",
        citations=[],
        rag_hits=[{"text": "No PII", "vector_score": 0.3, "bm25_score": 2.0}],
        tool_runs=[{"ok": False, "tool": "sql_safety_audit"}],
        latency_ms=8000.0,
    )
    assert bad["grade"] == "D"
    assert bad["checks"]["pii_clean"] is False


def test_live_v2_endpoints_and_sse_events(tmp_path: Path) -> None:
    settings = Settings(host="127.0.0.1", port=0, db_path=tmp_path / "v2.db")
    server, _ = create_server(settings)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # Built-in prompt library seeded
        prompts = json.loads(urllib.request.urlopen(f"{base}/api/prompts").read().decode())["prompts"]
        assert len(prompts) >= 5

        # Add custom prompt
        req = urllib.request.Request(
            f"{base}/api/prompts",
            data=json.dumps({"title": "SLA Audit", "category": "Ops", "template": "Audit {{city}} SLA"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        created_prm = json.loads(urllib.request.urlopen(req).read().decode())
        assert created_prm["variables"] == ["city"]

        # Stream chat triggering Memory capture + AST math tool + Quality eval
        chat_req = urllib.request.Request(
            f"{base}/api/chat/stream",
            data=json.dumps({
                "message": "Remember I prefer concise Python. Compute 1450 * 0.14 + 25",
                "agent_mode": True,
                "provider": "offline",
            }).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        sse = urllib.request.urlopen(chat_req).read().decode()
        assert "event: meta" in sse
        assert "event: tool" in sse
        assert "safe_math_eval" in sse
        assert "228" in sse
        assert "event: quality" in sse
        assert "event: done" in sse

        # Verify Memory Bank & Analytics dashboard
        mems = json.loads(urllib.request.urlopen(f"{base}/api/memories").read().decode())["memories"]
        assert len(mems) >= 1
        analytics = json.loads(urllib.request.urlopen(f"{base}/api/analytics").read().decode())
        assert analytics["stats"]["tool_runs"] >= 1
        assert analytics["stats"]["avg_quality_score"] > 0
    finally:
        server.shutdown()
        server.server_close()
