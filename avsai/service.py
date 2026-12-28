"""Core AVSAI v2.0 orchestration service: Memory, Tools, Context Budget, RAG, Guardrails, Quality & SSE."""

from __future__ import annotations

import json
import time
from typing import Any, Iterator

from .config import MODEL_CATALOG, PERSONAS, Settings, estimate_cost, estimate_tokens
from .context import assemble_context
from .data_tools import extract_artifacts
from .db import AVSAIDatabase
from .evaluator import evaluate_response
from .guardrails import scan_and_redact
from .memory import MemoryManager
from .offline_brain import generate_offline_reply
from .providers import ProviderError, call_provider
from .rag import HybridRAGIndex, chunk_document
from .tools import AVSAIToolbox


class AVSAIService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = AVSAIDatabase(settings.db_path)
        self.memory = MemoryManager(self.db)
        self.toolbox = AVSAIToolbox()

    def _build_rag_index(self, conv_id: str) -> tuple[HybridRAGIndex, list[dict[str, Any]]]:
        docs = self.db.list_documents(conversation_id=conv_id, include_content=True)
        chunks = []
        for doc in docs:
            chunks.extend(chunk_document(doc["id"], doc["filename"], doc["content"]))
        return HybridRAGIndex(chunks), docs

    def _auto_title(self, text: str) -> str:
        clean = " ".join(text.strip().split())
        return (clean[:46] + "…") if len(clean) > 46 else (clean or "New Chat")

    def stream_chat(
        self,
        conversation_id: str | None,
        user_message: str,
        provider: str | None = None,
        model: str | None = None,
        persona_id: str | None = None,
        temperature: float = 0.4,
        redact_pii: bool = False,
        agent_mode: bool = True,
        edit_from_message_id: str | None = None,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yields (event_name, payload) tuples for Server-Sent Events streaming."""
        start = time.perf_counter()

        # Resolve or create conversation
        if conversation_id:
            conv = self.db.get_conversation(conversation_id)
            if not conv:
                raise ValueError(f"Conversation not found: {conversation_id}")
        else:
            use_prov = provider or self.settings.default_provider
            default_model = MODEL_CATALOG.get(use_prov, MODEL_CATALOG["offline"])[0]["id"]
            conv = self.db.create_conversation(
                title=self._auto_title(user_message),
                persona_id=persona_id or "general",
                provider=use_prov,
                model=model or default_model,
            )
            conversation_id = conv["id"]

        use_prov = provider or conv["provider"] or "offline"
        fallback_model = MODEL_CATALOG.get(use_prov, MODEL_CATALOG["offline"])[0]["id"]
        use_model = model or conv["model"] or fallback_model
        use_persona = persona_id or conv["persona_id"] or "general"

        self.db.update_conversation(
            conversation_id,
            provider=use_prov,
            model=use_model,
            persona_id=use_persona,
        )

        if edit_from_message_id:
            self.db.delete_messages_from(conversation_id, edit_from_message_id)

        # Guardrails
        sanitized_input, warnings = scan_and_redact(user_message, redact_pii=redact_pii)
        history_before = self.db.list_messages(conversation_id)
        if not history_before:
            self.db.update_conversation(conversation_id, title=self._auto_title(sanitized_input))

        user_msg_row = self.db.add_message(
            conversation_id=conversation_id,
            role="user",
            content=sanitized_input,
            warnings=warnings,
        )

        # M1: Auto-capture explicit user memories & recall relevant ones
        new_memories = self.memory.auto_capture(sanitized_input, conversation_id=conversation_id)
        recalled_memories = self.memory.recall(sanitized_input, top_k=5)

        # Hybrid RAG retrieval
        rag_index, docs = self._build_rag_index(conversation_id)
        rag_hits = rag_index.search(sanitized_input, top_k=4)
        citations = [
            {
                "chunk_id": h["chunk_id"],
                "filename": h["filename"],
                "heading": h["heading"],
                "lines": h["lines"],
                "snippet": h["snippet"],
                "rrf_score": h["rrf_score"],
            }
            for h in rag_hits
        ]

        # M2: Agent Mode safe tool calling
        tool_runs: list[dict[str, Any]] = []
        if agent_mode:
            tool_runs = self.toolbox.plan_and_run(sanitized_input, rag_index, docs)

        # M3: Context Window Budgeting & Extractive Compression
        persona_prompt = PERSONAS.get(use_persona, PERSONAS["general"])["system_prompt"]
        ctx = assemble_context(
            model=use_model,
            persona_prompt=persona_prompt,
            custom_system_prompt=conv.get("custom_system_prompt", ""),
            memories=recalled_memories,
            rag_hits=rag_hits,
            history=history_before,
            current_user_msg=user_msg_row,
        )

        yield (
            "meta",
            {
                "conversation_id": conversation_id,
                "user_message": user_msg_row,
                "provider": use_prov,
                "model": use_model,
                "warnings": warnings,
                "citations": citations,
                "memories_saved": new_memories,
                "memories_used": recalled_memories,
                "context_budget": ctx["budget"],
                "summary_applied": ctx["summary_applied"],
            },
        )

        for tr in tool_runs:
            yield ("tool", tr)

        # Generate answer via live provider or upgraded Smart Offline Engine
        if use_prov == "offline":
            reply_text = generate_offline_reply(
                sanitized_input,
                use_persona,
                rag_hits,
                docs,
                history_before,
                memories=recalled_memories,
                tool_runs=tool_runs,
            )
        else:
            try:
                reply_text = call_provider(
                    self.settings, use_prov, use_model, ctx["system_prompt"], ctx["messages"], temperature
                )
            except ProviderError as exc:
                warnings.append(f"Provider fallback ({use_prov}): {exc}")
                reply_text = (
                    f"> **Note:** Could not reach `{use_prov}` ({exc}). Falling back to **AVSAI Smart Local**.\n\n"
                    + generate_offline_reply(
                        sanitized_input,
                        use_persona,
                        rag_hits,
                        docs,
                        history_before,
                        memories=recalled_memories,
                        tool_runs=tool_runs,
                    )
                )

        # Stream words smoothly over SSE
        words = reply_text.split(" ")
        chunk_size = 3
        for idx in range(0, len(words), chunk_size):
            piece = " ".join(words[idx : idx + chunk_size])
            if idx + chunk_size < len(words):
                piece += " "
            yield ("token", {"delta": piece})

        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        in_tokens = ctx["budget"]["total_input_tokens"]
        out_tokens = estimate_tokens(reply_text)
        cost = estimate_cost(use_prov, use_model, in_tokens, out_tokens)

        assistant_msg = self.db.add_message(
            conversation_id=conversation_id,
            role="assistant",
            content=reply_text,
            citations=citations,
            warnings=warnings,
            provider=use_prov,
            model=use_model,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            latency_ms=elapsed_ms,
            cost_usd=cost,
        )

        # Persist tool runs linked to assistant message
        saved_tools = []
        for tr in tool_runs:
            saved_tools.append(
                self.db.add_tool_run(
                    conversation_id=conversation_id,
                    message_id=assistant_msg["id"],
                    tool_name=tr["tool"],
                    ok=bool(tr.get("ok")),
                    duration_ms=float(tr.get("duration_ms", 0.0)),
                    output=tr.get("output", {"error": tr.get("error", "")}),
                )
            )
        assistant_msg["tool_runs"] = saved_tools

        # M5: Automated Quality Evaluation Gate
        quality_raw = evaluate_response(
            answer=reply_text,
            citations=citations,
            rag_hits=rag_hits,
            tool_runs=tool_runs,
            latency_ms=elapsed_ms,
        )
        saved_quality = self.db.add_evaluation(
            conversation_id=conversation_id,
            message_id=assistant_msg["id"],
            score=quality_raw["score"],
            grade=quality_raw["grade"],
            checks=quality_raw["checks"],
            notes=quality_raw["notes"],
        )
        assistant_msg["quality"] = saved_quality
        yield ("quality", saved_quality)

        # Auto-extract Artifacts (HTML, SVG, SQL, Python, JSON, Mermaid)
        created_artifacts = []
        for art in extract_artifacts(reply_text):
            saved = self.db.add_artifact(
                conversation_id=conversation_id,
                message_id=assistant_msg["id"],
                title=art["title"],
                kind=art["kind"],
                language=art["language"],
                content=art["content"],
            )
            created_artifacts.append(saved)
            yield ("artifact", saved)

        yield (
            "done",
            {
                "conversation": self.db.get_conversation(conversation_id),
                "message": assistant_msg,
                "artifacts": created_artifacts,
                "context_budget": ctx["budget"],
                "stats": self.db.get_stats(),
            },
        )

    def export_conversation(self, conv_id: str, fmt: str = "md") -> tuple[str, str, str] | None:
        conv = self.db.get_full_conversation(conv_id)
        if not conv:
            return None
        safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in conv["title"])[:40] or conv_id
        if fmt == "json":
            return (json.dumps(conv, indent=2), "application/json; charset=utf-8", f"{safe_title}.json")
        lines = [
            f"# {conv['title']}",
            "",
            f"- **Persona:** `{conv['persona_id']}`",
            f"- **Model:** `{conv['provider']} / {conv['model']}`",
            "",
        ]
        for m in conv["messages"]:
            role = "You" if m["role"] == "user" else "AVSAI"
            lines.extend([f"## {role}", "", m["content"], ""])
        return ("\n".join(lines), "text/markdown; charset=utf-8", f"{safe_title}.md")
