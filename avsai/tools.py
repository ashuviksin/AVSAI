"""M2: Safe Agentic Tool Calling Engine (AST math, CSV analytics, read-only SQL check, RAG, Memory)."""

from __future__ import annotations

import ast
import operator
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from .data_tools import profile_csv
from .rag import HybridRAGIndex

_OPS: dict[type[ast.AST], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_MATH_EXPR_RE = re.compile(r"([0-9][0-9\s\.\+\-\*\/\(\)%]{2,}[0-9\)])")
_FORBIDDEN_SQL = frozenset(
    {"insert", "update", "delete", "drop", "alter", "truncate", "create", "replace", "attach", "pragma", "grant", "revoke", "exec"}
)


def safe_math_eval(expression: str) -> float:
    """Evaluate arithmetic expressions strictly via Python AST (zero eval() risk)."""
    clean = expression.strip().replace("%", "/100")
    tree = ast.parse(clean, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("Exponent too large (max 10).")
            return float(_OPS[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return float(_OPS[type(node.op)](_eval(node.operand)))
        raise ValueError(f"Unsupported expression node: {type(node).__name__}")

    return round(_eval(tree), 4)


def validate_read_only_sql(sql: str, max_rows: int = 100) -> dict[str, Any]:
    """Static read-only SQL safety auditor for user-submitted or generated queries."""
    raw = sql.strip()
    if raw.endswith(";"):
        raw = raw[:-1].strip()
    stripped = re.sub(r"'(?:''|[^'])*'", "''", raw)
    errors: list[str] = []

    if not stripped:
        return {"valid": False, "errors": ["SQL query is empty."], "sanitized_sql": None}
    if re.search(r"(--|/\*|\*/)", stripped):
        errors.append("SQL comments (-- or /* */) are blocked.")
    if ";" in stripped:
        errors.append("Multiple statements are blocked.")
    first = stripped.split()[0].lower()
    if first not in {"select", "with"}:
        errors.append("Only SELECT or WITH ... SELECT queries are permitted.")
    tokens = set(re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", stripped.lower()))
    blocked = sorted(tokens & _FORBIDDEN_SQL)
    if blocked:
        errors.append(f"Forbidden SQL keyword(s): {', '.join(blocked)}")

    if errors:
        return {"valid": False, "errors": errors, "sanitized_sql": None}

    if re.search(r"\blimit\s+\d+\b", stripped, re.IGNORECASE):
        sanitized = raw
    else:
        sanitized = f"{raw}\nLIMIT {max_rows}"
    return {"valid": True, "errors": [], "sanitized_sql": sanitized}


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., dict[str, Any]]


class AVSAIToolbox:
    """Registry & safe agentic dispatcher for AVSAI built-in tools."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self.register(
            ToolDefinition(
                name="safe_math_eval",
                description="Safely evaluates arithmetic expressions via Python AST.",
                input_schema={"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]},
                handler=lambda expression: {"expression": expression, "result": safe_math_eval(expression)},
            )
        )
        self.register(
            ToolDefinition(
                name="sql_safety_audit",
                description="Audits SQL queries for read-only safety, comments, DML/DDL, and row limits.",
                input_schema={"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
                handler=lambda sql: validate_read_only_sql(sql),
            )
        )
        self.register(
            ToolDefinition(
                name="csv_profiler",
                description="Profiles uploaded CSV files with pandas (shape, nulls, stats, sample rows).",
                input_schema={"type": "object", "properties": {"filename": {"type": "string"}, "content": {"type": "string"}}},
                handler=lambda filename, content: profile_csv(filename, content),
            )
        )
        self.register(
            ToolDefinition(
                name="hybrid_rag_search",
                description="Retrieves grounded passages via Okapi BM25 + Cosine Vector RRF.",
                input_schema={"type": "object", "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}}},
                handler=lambda query, rag_index, top_k=4: {"hits": rag_index.search(query, top_k=top_k)},
            )
        )

    def register(self, tool: ToolDefinition) -> None:
        self._tools[tool.name] = tool

    def list_specs(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema}
            for t in self._tools.values()
        ]

    def execute(self, name: str, **kwargs: Any) -> dict[str, Any]:
        if name not in self._tools:
            return {"ok": False, "tool": name, "duration_ms": 0.0, "error": f"Unknown tool: {name}"}
        start = time.perf_counter()
        try:
            output = self._tools[name].handler(**kwargs)
            dur = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": True, "tool": name, "duration_ms": dur, "output": output}
        except Exception as exc:  # noqa: BLE001
            dur = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": False, "tool": name, "duration_ms": dur, "error": str(exc)}

    def plan_and_run(
        self,
        user_message: str,
        rag_index: HybridRAGIndex,
        documents: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Select and invoke appropriate tools safely for Agent Mode."""
        runs: list[dict[str, Any]] = []
        lower = user_message.lower()

        # 1. Safe arithmetic calculation
        math_match = _MATH_EXPR_RE.search(user_message)
        if math_match and any(op in math_match.group(1) for op in "+-*/") and any(
            k in lower for k in ["calc", "compute", "what is", "evaluate", "math", "solve", "total", "percent", "%", "sum"]
        ):
            expr = math_match.group(1).strip()
            runs.append(self.execute("safe_math_eval", expression=expr))

        # 2. Inline SQL audit when user pastes a query
        sql_block = re.search(r"```sql\s*([\s\S]*?)```", user_message, re.IGNORECASE)
        if sql_block:
            runs.append(self.execute("sql_safety_audit", sql=sql_block.group(1)))
        elif re.match(r"^\s*(?:audit|check|validate)\s+(?:sql\s*:\s*)?((?:select|with|drop|delete|update|insert)\b.+)", user_message, re.IGNORECASE | re.DOTALL):
            q_sql = re.sub(r"^\s*(?:audit|check|validate)\s+(?:sql\s*:\s*)?", "", user_message, flags=re.IGNORECASE).strip()
            runs.append(self.execute("sql_safety_audit", sql=q_sql))

        # 3. CSV profiler when CSV uploaded and user requests data stats
        csv_docs = [d for d in documents if d["file_type"] == "csv"]
        if csv_docs and any(k in lower for k in ["csv", "dataset", "column", "null", "profile", "analyze", "stats", "rows"]):
            latest = csv_docs[0]
            runs.append(self.execute("csv_profiler", filename=latest["filename"], content=latest["content"]))

        # 4. Hybrid RAG lookup whenever docs exist
        if rag_index.chunks:
            res = self.execute("hybrid_rag_search", query=user_message, rag_index=rag_index, top_k=4)
            # Keep serialized summary compact for SSE / DB logs
            hits = res.get("output", {}).get("hits", [])
            runs.append(
                {
                    "ok": res["ok"],
                    "tool": "hybrid_rag_search",
                    "duration_ms": res["duration_ms"],
                    "output": {"hit_count": len(hits), "top_chunks": [h["chunk_id"] for h in hits[:3]]},
                }
            )

        return runs
