"""M3: Context Window Manager, Token Budgeter & Extractive History Summarizer."""

from __future__ import annotations

from typing import Any

from .config import estimate_tokens

MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "avsai-local-v1": 16000,
    "gpt-4o-mini": 128000,
    "gpt-4o": 128000,
    "claude-3-5-haiku-latest": 200000,
    "claude-3-5-sonnet-latest": 200000,
    "gemini-2.0-flash": 1048576,
    "gemini-2.5-pro": 1048576,
    "llama3.2": 32768,
    "qwen2.5-coder": 32768,
}


def summarize_older_turns(messages: list[dict[str, Any]], max_chars: int = 500) -> str:
    """Create a compact extractive summary of older turns pushed out of the active window."""
    if not messages:
        return ""
    lines: list[str] = []
    for m in messages:
        role = "User" if m["role"] == "user" else "AVSAI"
        snippet = " ".join(str(m["content"]).split())
        if len(snippet) > 90:
            snippet = snippet[:87] + "..."
        lines.append(f"- {role}: {snippet}")
    joined = "\n".join(lines)
    return joined[:max_chars] + ("…" if len(joined) > max_chars else "")


def assemble_context(
    model: str,
    persona_prompt: str,
    custom_system_prompt: str,
    memories: list[dict[str, Any]],
    rag_hits: list[dict[str, Any]],
    history: list[dict[str, Any]],
    current_user_msg: dict[str, Any],
    max_history_tokens: int = 2400,
) -> dict[str, Any]:
    """Assemble layered system prompt + token-budgeted history + utilization telemetry."""
    sections = [persona_prompt.strip()]
    if custom_system_prompt.strip():
        sections.append(f"Custom Instructions:\n{custom_system_prompt.strip()}")

    if memories:
        mem_lines = "\n".join(f"- ({m['category']}) {m['content']}" for m in memories)
        sections.append(f"Persistent User Memories:\n{mem_lines}")

    if rag_hits:
        ctx = "\n\n".join(
            f"[{h['chunk_id']} | {h['filename']} | {h['lines']}]\n{h['text']}" for h in rag_hits
        )
        sections.append(f"Grounded Document Context (cite exact chunk_id when used):\n{ctx}")

    # Keep newest turns fitting inside max_history_tokens, summarize older ones
    kept: list[dict[str, str]] = []
    used_hist_tokens = 0
    overflow: list[dict[str, Any]] = []
    for m in reversed(history):
        mtok = estimate_tokens(m["content"])
        if used_hist_tokens + mtok <= max_history_tokens or len(kept) < 2:
            kept.append({"role": m["role"], "content": m["content"]})
            used_hist_tokens += mtok
        else:
            overflow.append(m)
    kept.reverse()
    overflow.reverse()

    summary_text = ""
    if overflow:
        summary_text = summarize_older_turns(overflow)
        sections.append(f"Earlier Conversation Summary ({len(overflow)} turns compressed):\n{summary_text}")

    system_prompt = "\n\n".join(sections)
    llm_messages = [*kept, {"role": "user", "content": current_user_msg["content"]}]

    sys_tokens = estimate_tokens(system_prompt)
    msg_tokens = sum(estimate_tokens(m["content"]) for m in llm_messages)
    total_tokens = sys_tokens + msg_tokens
    window = MODEL_CONTEXT_WINDOWS.get(model, 16000)

    return {
        "system_prompt": system_prompt,
        "messages": llm_messages,
        "summary_applied": bool(overflow),
        "compressed_turns": len(overflow),
        "budget": {
            "model_window": window,
            "system_tokens": sys_tokens,
            "history_tokens": msg_tokens,
            "total_input_tokens": total_tokens,
            "utilization_pct": round(min(100.0, (total_tokens / max(window, 1)) * 100.0), 2),
        },
    }
