"""CSV data profiler (pandas) and automatic Claude-style Artifact extractor."""

from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd

_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+-]*)\n(.*?)```", re.DOTALL)


def profile_csv(filename: str, csv_text: str) -> dict[str, Any]:
    """Compute schema, nulls, descriptive statistics, and sample rows for an uploaded CSV."""
    df = pd.read_csv(io.StringIO(csv_text))
    num_cols = df.select_dtypes(include="number").columns.tolist()
    summary_stats: dict[str, dict[str, float]] = {}
    for col in num_cols[:8]:
        series = df[col].dropna()
        if len(series):
            summary_stats[col] = {
                "mean": round(float(series.mean()), 2),
                "min": round(float(series.min()), 2),
                "max": round(float(series.max()), 2),
                "median": round(float(series.median()), 2),
            }
    return {
        "filename": filename,
        "rows": int(df.shape[0]),
        "columns": int(df.shape[1]),
        "column_types": {c: str(df[c].dtype) for c in df.columns},
        "missing_values": {c: int(df[c].isna().sum()) for c in df.columns if int(df[c].isna().sum()) > 0},
        "numeric_summary": summary_stats,
        "sample_rows": df.head(5).fillna("").to_dict(orient="records"),
    }


def extract_artifacts(markdown_text: str) -> list[dict[str, str]]:
    """Extract substantial fenced code/HTML/SVG/SQL/JSON blocks into Artifacts side panel."""
    artifacts: list[dict[str, str]] = []
    for idx, match in enumerate(_FENCE_RE.finditer(markdown_text), start=1):
        lang = (match.group(1) or "text").lower().strip()
        body = match.group(2).strip()
        # Only promote meaningful blocks (>= 4 lines or >= 120 chars)
        if body.count("\n") < 3 and len(body) < 120:
            continue
        if lang in {"html", "htm"}:
            kind, title = "html", f"Interactive HTML Artifact {idx}"
        elif lang == "svg":
            kind, title = "svg", f"SVG Diagram Artifact {idx}"
        elif lang == "mermaid":
            kind, title = "mermaid", f"Architecture Diagram {idx}"
        elif lang == "json":
            kind, title = "json", f"JSON Schema / Payload {idx}"
        elif lang == "sql":
            kind, title = "code", f"SQL Query Artifact {idx}"
        elif lang in {"markdown", "md"}:
            kind, title = "markdown", f"Document Artifact {idx}"
        else:
            kind, title = "code", f"{lang.upper()} Artifact {idx}"
        artifacts.append({"title": title, "kind": kind, "language": lang, "content": body})
    return artifacts
