"""Configuration, model catalog, pricing, and persona presets for AVSAI."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

PERSONAS: dict[str, dict[str, str]] = {
    "general": {
        "id": "general",
        "name": "AVSAI General",
        "badge": "Balanced",
        "description": "Clear, thoughtful assistant for writing, brainstorming, research, and daily work.",
        "system_prompt": (
            "You are AVSAI, an accurate, structured, and helpful AI assistant. "
            "Cite uploaded documents when used, produce clean artifacts for code or specs, "
            "and clearly state uncertainty instead of inventing facts."
        ),
    },
    "genai_engineer": {
        "id": "genai_engineer",
        "name": "Gen AI Architect",
        "badge": "RAG & Agents",
        "description": "Designs RAG pipelines, LangGraph workflows, prompt schemas, and guardrails.",
        "system_prompt": (
            "You are a Staff Generative AI Engineer specializing in RAG, LangGraph, LangChain, "
            "ChromaDB, structured JSON outputs, citation verification, and production LLM reliability. "
            "Think in systems, failure modes, latency, and evaluation metrics."
        ),
    },
    "sql_analyst": {
        "id": "sql_analyst",
        "name": "SQL & BI Analyst",
        "badge": "Data",
        "description": "Writes read-only SQL CTEs/window functions, DAX formulas, and funnel diagnostics.",
        "system_prompt": (
            "You are a Senior Analytics Engineer. Write clean, read-only SQL (CTEs, window functions, "
            "NULL-safe divisions), explain business logic, and flag data-quality assumptions."
        ),
    },
    "code_reviewer": {
        "id": "code_reviewer",
        "name": "Code Reviewer",
        "badge": "Engineering",
        "description": "Audits code for bugs, security issues, performance, and clean tests.",
        "system_prompt": (
            "You are a pragmatic Senior Software Engineer reviewing code. Highlight concrete bugs, "
            "security risks, edge cases, and minimal high-leverage refactors with tests."
        ),
    },
    "ai_evaluator": {
        "id": "ai_evaluator",
        "name": "AI Evaluator / Red-Team",
        "badge": "Evals",
        "description": "Critiques prompts, builds golden test sets, and tests hallucination & safety risks.",
        "system_prompt": (
            "You are an AI Safety & Evaluation Engineer. Build structured rubrics, adversarial test cases, "
            "hallucination checks, numeric fidelity rules, and measurable pass/fail criteria."
        ),
    },
}

MODEL_CATALOG: dict[str, list[dict]] = {
    "offline": [
        {"id": "avsai-local-v1", "label": "AVSAI Smart Local (Zero Key)", "in_per_1k": 0.0, "out_per_1k": 0.0},
    ],
    "openai": [
        {"id": "gpt-4o-mini", "label": "GPT-4o mini", "in_per_1k": 0.00015, "out_per_1k": 0.00060},
        {"id": "gpt-4o", "label": "GPT-4o", "in_per_1k": 0.00250, "out_per_1k": 0.01000},
    ],
    "anthropic": [
        {"id": "claude-3-5-haiku-latest", "label": "Claude 3.5 Haiku", "in_per_1k": 0.00080, "out_per_1k": 0.00400},
        {"id": "claude-3-5-sonnet-latest", "label": "Claude 3.5 Sonnet", "in_per_1k": 0.00300, "out_per_1k": 0.01500},
    ],
    "gemini": [
        {"id": "gemini-2.0-flash", "label": "Gemini 2.0 Flash", "in_per_1k": 0.00010, "out_per_1k": 0.00040},
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro", "in_per_1k": 0.00125, "out_per_1k": 0.00500},
    ],
    "ollama": [
        {"id": "llama3.2", "label": "Llama 3.2 (Ollama Local)", "in_per_1k": 0.0, "out_per_1k": 0.0},
        {"id": "qwen2.5-coder", "label": "Qwen 2.5 Coder (Ollama)", "in_per_1k": 0.0, "out_per_1k": 0.0},
    ],
}


def estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4) if text else 0


def estimate_cost(provider: str, model: str, input_tokens: int, output_tokens: int) -> float:
    models = MODEL_CATALOG.get(provider, [])
    pricing = next((m for m in models if m["id"] == model), {"in_per_1k": 0.0, "out_per_1k": 0.0})
    cost = (input_tokens / 1000.0) * pricing["in_per_1k"] + (output_tokens / 1000.0) * pricing["out_per_1k"]
    return round(cost, 6)


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 8787
    db_path: Path = field(default_factory=lambda: ROOT_DIR / "data" / "avsai.db")
    web_dir: Path = field(default_factory=lambda: ROOT_DIR / "web")
    default_provider: str = "offline"
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"


def load_settings() -> Settings:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT_DIR / ".env")
    except ImportError:
        pass

    db_env = os.getenv("AVSAI_DB_PATH", "")
    return Settings(
        host=os.getenv("AVSAI_HOST", "127.0.0.1"),
        port=int(os.getenv("AVSAI_PORT", "8787")),
        db_path=Path(db_env) if db_env else ROOT_DIR / "data" / "avsai.db",
        default_provider=os.getenv("AVSAI_DEFAULT_PROVIDER", "offline"),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
    )
