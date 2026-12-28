"""Zero-API-key Smart Offline Engine for AVSAI (RAG answers, CSV analysis, SQL/HTML/Python Artifacts)."""

from __future__ import annotations

from typing import Any

from .data_tools import profile_csv


def generate_offline_reply(
    user_query: str,
    persona_id: str,
    rag_hits: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    history: list[dict[str, str]],
    memories: list[dict[str, Any]] | None = None,
    tool_runs: list[dict[str, Any]] | None = None,
) -> str:
    q = user_query.lower().strip()
    tool_runs = tool_runs or []
    memories = memories or []

    # 0. Surface real Agent-Mode tool results first (AST math & SQL safety audit)
    math_run = next((t for t in tool_runs if t.get("tool") == "safe_math_eval" and t.get("ok")), None)
    if math_run:
        out = math_run["output"]
        return (
            f"### Safe AST Calculation\n\n"
            f"- **Expression:** `{out['expression']}`\n"
            f"- **Result:** **`{out['result']}`**\n"
            f"- **Latency:** `{math_run['duration_ms']} ms` *(executed via Python AST — zero `eval()` risk)*"
        )

    sql_audit = next((t for t in tool_runs if t.get("tool") == "sql_safety_audit"), None)
    if sql_audit:
        out = sql_audit.get("output", {})
        if out.get("valid"):
            return (
                f"### SQL Safety Audit: **PASSED ✅**\n\n"
                f"Your query is read-only and row-bounded:\n\n```sql\n{out['sanitized_sql']}\n```\n\n"
                f"*Verified with `sql_safety_audit` in `{sql_audit['duration_ms']} ms`.*"
            )
        errs = "\n".join(f"- {e}" for e in out.get("errors", []))
        return (
            f"### SQL Safety Audit: **BLOCKED ⛔**\n\n"
            f"Violations detected:\n{errs}\n\n"
            f"*Rewrite as a single `SELECT` or `WITH ... SELECT` statement without comments or DDL/DML.*"
        )

    # 1. If the user asks about an uploaded CSV, run real pandas profiling!
    csv_docs = [d for d in documents if d["file_type"] == "csv"]
    if csv_docs and any(k in q for k in ["csv", "data", "dataset", "column", "summary", "profile", "analyze", "stats", "rows", "null"]):
        latest = csv_docs[0]
        prof = profile_csv(latest["filename"], latest["content"])
        stat_lines = [
            f"| `{col}` | {s['mean']} | {s['min']} | {s['median']} | {s['max']} |"
            for col, s in prof["numeric_summary"].items()
        ]
        missing = (
            ", ".join(f"`{k}` ({v})" for k, v in prof["missing_values"].items())
            if prof["missing_values"]
            else "None detected"
        )
        return (
            f"### CSV Profile: `{prof['filename']}`\n\n"
            f"- **Shape:** {prof['rows']} rows × {prof['columns']} columns\n"
            f"- **Missing values:** {missing}\n\n"
            f"| Column | Mean | Min | Median | Max |\n|---|---:|---:|---:|---:|\n"
            + ("\n".join(stat_lines) if stat_lines else "| *(no numeric columns)* | - | - | - | - |")
            + "\n\n```json\n"
            + __import__("json").dumps(prof["sample_rows"], indent=2)
            + "\n```\n\n*Computed locally with pandas inside AVSAI (no API key required).* "
            "Connect OpenAI/Claude/Gemini in **Settings** for free-form narrative insights."
        )

    # 2. Grounded Hybrid RAG answer when uploaded documents match strongly!
    strong_hits = [h for h in rag_hits if h["vector_score"] >= 0.16 or h["bm25_score"] >= 1.4]
    if strong_hits:
        top = strong_hits[0]
        bullets = [
            f"- **`{h['chunk_id']}`** (*{h['filename']}*, `{h['lines']}` — RRF `{h['rrf_score']}`): {h['snippet']}"
            for h in strong_hits[:3]
        ]
        return (
            f"### Answer from Your Uploaded Knowledge Base\n\n"
            f"{top['text']}\n\n"
            f"**Sources Retrieved (Hybrid BM25 + Vector RRF):**\n"
            + "\n".join(bullets)
            + "\n\n*Switch to OpenAI, Claude, Gemini, or Ollama in **Settings** for multi-document synthesis.*"
        )

    # 3. Live HTML / SVG / UI Artifact demo requests
    if any(k in q for k in ["html", "dashboard", "landing page", "card", "widget", "svg", "artifact", "ui"]):
        return (
            "Here is a live interactive HTML **KPI Card Artifact** — open the **Artifacts** panel on the right and click **Preview**!\n\n"
            "```html\n"
            "<!DOCTYPE html>\n"
            "<html><head><style>\n"
            "  body{font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;padding:28px;margin:0}\n"
            "  .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}\n"
            "  .card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:20px}\n"
            "  .lbl{font-size:12px;color:#94a3b8;text-transform:uppercase;letter-spacing:.08em}\n"
            "  .val{font-size:32px;font-weight:800;color:#38bdf8;margin:8px 0 4px}\n"
            "  .delta{font-size:13px;color:#34d399}\n"
            "</style></head><body>\n"
            "  <h2 style='margin:0 0 18px'>AVSAI Live Ops Snapshot (Sample)</h2>\n"
            "  <div class='grid'>\n"
            "    <div class='card'><div class='lbl'>Reporting Speed</div><div class='val'>~70%</div><div class='delta'>faster in controlled testing</div></div>\n"
            "    <div class='card'><div class='lbl'>RAG Citations</div><div class='val'>100%</div><div class='delta'>verified chunk provenance</div></div>\n"
            "    <div class='card'><div class='lbl'>Guardrail Mode</div><div class='val'>ON</div><div class='delta'>read-only SQL + PII filter</div></div>\n"
            "  </div>\n"
            "</body></html>\n"
            "```\n\nAsk me to customize colors, add charts, or connect a live LLM in **Settings**!"
        )

    # 4. SQL / analytics request
    if any(k in q for k in ["sql", "cte", "window", "query", "funnel", "cohort", "aov", "sla"]):
        return (
            "Here is a production-safe, **read-only SQL CTE + window function** template for funnel & SLA tracking:\n\n"
            "```sql\n"
            "WITH daily_funnel AS (\n"
            "    SELECT\n"
            "        session_date,\n"
            "        cluster_id,\n"
            "        SUM(viewed_menu) AS menu_views,\n"
            "        SUM(added_to_cart) AS cart_adds,\n"
            "        SUM(reached_checkout) AS checkouts,\n"
            "        SUM(completed_order) AS completed_orders\n"
            "    FROM funnel_sessions\n"
            "    GROUP BY session_date, cluster_id\n"
            ")\n"
            "SELECT\n"
            "    session_date,\n"
            "    cluster_id,\n"
            "    ROUND(100.0 * completed_orders / NULLIF(checkouts, 0), 2) AS checkout_conv_pct,\n"
            "    ROUND(AVG(completed_orders) OVER (\n"
            "        PARTITION BY cluster_id ORDER BY session_date\n"
            "        ROWS BETWEEN 6 PRECEDING AND CURRENT ROW\n"
            "    ), 1) AS rolling_7d_orders\n"
            "FROM daily_funnel\n"
            "ORDER BY session_date DESC, checkout_conv_pct ASC\n"
            "LIMIT 100;\n"
            "```\n\n"
            "**Safety checklist:** `NULLIF` prevents divide-by-zero, `LIMIT 100` bounds scans, and execute with a dedicated `SELECT`-only DB user."
        )

    # 5. RAG / LangGraph / Evaluation / Python engineering prompt
    if any(k in q for k in ["rag", "langgraph", "langchain", "agent", "eval", "hallucination", "chromadb", "python"]):
        return (
            "### Production-Ready RAG + Eval Blueprint (`AVSAI`)\n\n"
            "Here is a clean pattern combining **relevance gating**, **strict JSON output**, and **citation verification**:\n\n"
            "```python\n"
            "from dataclasses import dataclass\n\n"
            "@dataclass\n"
            "class VerifiedAnswer:\n"
            "    answer: str\n"
            "    citations: list[str]\n"
            "    abstained: bool\n"
            "    reason: str | None = None\n\n"
            "def verify_citations(answer: str, cited_ids: list[str], retrieved_ids: set[str]) -> VerifiedAnswer:\n"
            "    valid = [cid for cid in cited_ids if cid in retrieved_ids]\n"
            "    if not valid:\n"
            "        return VerifiedAnswer(\n"
            "            answer='Insufficient verified context to answer reliably.',\n"
            "            citations=[],\n"
            "            abstained=True,\n"
            "            reason='No cited chunk matched retrieved context.',\n"
            "        )\n"
            "    return VerifiedAnswer(answer=answer, citations=valid, abstained=False)\n"
            "```\n\n"
            "**Recommended eval metrics:** Retrieval Recall@K · Citation Validity · Numeric Fidelity · Abstention Accuracy · PII Clean Rate · Latency P95."
        )

    # 6. General helpful welcome / fallback response
    turns = len([m for m in history if m["role"] == "user"])
    mem_note = ""
    if memories:
        mem_note = "\n\n**Active Memories Applied:**\n" + "\n".join(
            f"- *({m['category']})* {m['content']}" for m in memories[:3]
        )
    return (
        f"I'm **AVSAI v2.0** running in **Smart Local Mode** *(persona: `{persona_id}`, turn {turns + 1} — zero API key used)*.\n\n"
        "Here is what works **instantly offline** right now:\n"
        "- **Persistent Memory:** Say *\"Remember I prefer concise Python\"* — I extract, save, and recall it automatically.\n"
        "- **Agent Mode Tools:** Ask *\"Compute 1450 * 0.14 + 25\"* (AST math) or *\"Audit SQL: SELECT * FROM orders; DROP TABLE orders;\"*.\n"
        "- **Hybrid RAG & CSVs:** Attach `.md`, `.txt`, `.json`, `.py`, `.sql`, or `.csv` files for citation lookup and **pandas** profiling.\n"
        "- **Slash Prompts:** Type `/` in the composer to open versioned templates.\n"
        "- **Live Artifacts:** Ask for an **HTML KPI card**, **SQL funnel query**, or **RAG Python blueprint**.\n"
        f"{mem_note}\n\n"
        f"> *Your prompt received:* \"{user_query}\""
    )
