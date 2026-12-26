"""Core AVSAI orchestration service: RAG grounding, guardrails, streaming, artifacts & export."""

from __future__ import annotations

import json
import time
from typing import Any, Iterator

from .config import MODEL_CATALOG, PERSONAS, Settings, estimate_cost, estimate_tokens
from .data_tools import extract_artifacts
from .db import AVSAIDatabase
from .guardrails import scan_and_redact
from .offline_brain import generate_offline_reply
from .providers import ProviderError, call_provider
from .rag import HybridRAGIndex, chunk_document


class AVSAIService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = AVSAIDatabase(settings.db_path)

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
        edit_from_message_id: str | None = None,
    ) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yields (event_name, json_payload) tuples suitable for Server-Sent Events."""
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

        # Support editing & regenerating from an earlier turn
        if edit_from_message_id:
            self.db.delete_messages_from(conversation_id, edit_from_message_id)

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

        # Retrieve RAG citations from uploaded docs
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

        yield (
            "meta",
            {
                "conversation_id": conversation_id,
                "user_message": user_msg_row,
                "provider": use_prov,
                "model": use_model,
                "warnings": warnings,
                "citations": citations,
            },
        )

        persona_prompt = PERSONAS.get(use_persona, PERSONAS["general"])["system_prompt"]
        custom_prompt = conv.get("custom_system_prompt", "").strip()
        system_prompt = f"{persona_prompt}\n\n{custom_prompt}".strip() if custom_prompt else persona_prompt

        if rag_hits:
            ctx = "\n\n".join(
                f"[{h['chunk_id']} | {h['filename']} | {h['lines']}]\n{h['text']}" for h in rag_hits
            )
            system_prompt += f"\n\nGrounded Document Context (cite exact chunk_id when used):\n{ctx}"

        llm_messages = [
            {"role": m["role"], "content": m["content"]}
            for m in [*history_before[-12:], user_msg_row]
        ]

        # Call live provider or Smart Offline Engine (with clean fallback on error)
        if use_prov == "offline":
            reply_text = generate_offline_reply(sanitized_input, use_persona, rag_hits, docs, history_before)
        else:
            try:
                reply_text = call_provider(self.settings, use_prov, use_model, system_prompt, llm_messages, temperature)
            except ProviderError as exc:
                warnings.append(f"Provider fallback ({use_prov}): {exc}")
                reply_text = (
                    f"> **Note:** Could not reach `{use_prov}` ({exc}). Falling back to **AVSAI Smart Local**.\n\n"
                    + generate_offline_reply(sanitized_input, use_persona, rag_hits, docs, history_before)
                )

        # Simulate smooth word-chunk streaming over SSE
        words = reply_text.split(" ")
        chunk_size = 3
        for idx in range(0, len(words), chunk_size):
            piece = " ".join(words[idx : idx + chunk_size])
            if idx + chunk_size < len(words):
                piece += " "
            yield ("token", {"delta": piece})

        elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
        in_tokens = estimate_tokens(system_prompt + " ".join(m["content"] for m in llm_messages))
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

        # Auto-extract live Artifacts (HTML, SVG, SQL, Python, JSON, Mermaid)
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
        lines = [f"# {conv['title']}", "", f"- **Persona:** `{conv['persona_id']}`", f"- **Model:** `{conv['provider']} / {conv['model']}`", ""]
        for m in conv["messages"]:
            role = "You" if m["role"] == "user" else "AVSAI"
            lines.extend([f"## {role}", "", m["content"], ""])
        return ("\n".join(lines), "text/markdown; charset=utf-8", f"{safe_title}.md")
