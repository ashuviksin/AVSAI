"""M4: Built-in & Custom Prompt Template Library with {{variable}} interpolation."""

from __future__ import annotations

import hashlib
import re
from typing import Any

DEFAULT_PROMPT_TEMPLATES: list[dict[str, str]] = [
    {
        "slug": "rag_arch",
        "title": "RAG Architecture Design",
        "category": "Gen AI",
        "template": "Design a citation-backed RAG pipeline for {{use_case}} using LangChain, LangGraph, and ChromaDB. Include chunking strategy, relevance gating, structured JSON output, and evaluation metrics.",
    },
    {
        "slug": "sql_funnel",
        "title": "Read-Only SQL Funnel Query",
        "category": "SQL & BI",
        "template": "Write a production-safe, read-only SQL CTE + window function query to analyze {{metric}} across {{dimension}}. Use NULLIF for ratios, include a LIMIT cap, and list data-quality assumptions.",
    },
    {
        "slug": "eval_rubric",
        "title": "LLM Evaluation Rubric",
        "category": "AI Eval",
        "template": "Create a 6-criterion evaluation rubric and 5 adversarial test cases for {{feature}}. Cover JSON schema compliance, citation validity, numeric fidelity, abstention, PII leaks, and latency.",
    },
    {
        "slug": "code_audit",
        "title": "Security & Bug Code Review",
        "category": "Engineering",
        "template": "Audit this {{language}} code for security flaws, edge cases, race conditions, and test gaps. Suggest minimal high-leverage fixes:\n\n```{{language}}\n{{code}}\n```",
    },
    {
        "slug": "exec_brief",
        "title": "Executive Incident Brief",
        "category": "Operations",
        "template": "Summarize the operational issue below into a concise executive brief with Root Cause, Impact, Immediate Mitigation, and Next-48h Action Plan:\n\n{{details}}",
    },
]

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def template_hash(template: str) -> str:
    return hashlib.sha256(template.encode("utf-8")).hexdigest()[:10]


def extract_variables(template: str) -> list[str]:
    seen: list[str] = []
    for match in _VAR_RE.findall(template):
        if match not in seen:
            seen.append(match)
    return seen


def render_template(template: str, values: dict[str, Any]) -> str:
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1)
        val = values.get(key)
        return str(val) if val not in (None, "") else match.group(0)

    return _VAR_RE.sub(_sub, template)
