"""SQLite persistence repository for AVSAI (folders, conversations, messages, artifacts, docs)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS folders (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    folder_id TEXT REFERENCES folders(id) ON DELETE SET NULL,
    persona_id TEXT NOT NULL DEFAULT 'general',
    custom_system_prompt TEXT DEFAULT '',
    provider TEXT NOT NULL DEFAULT 'offline',
    model TEXT NOT NULL DEFAULT 'avsai-local-v1',
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    citations_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    provider TEXT,
    model TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    feedback INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    message_id TEXT REFERENCES messages(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'text',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    file_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    content TEXT NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'preference',
    source_conv_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
    id TEXT PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    template TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    sha256 TEXT NOT NULL,
    is_builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_runs (
    id TEXT PRIMARY KEY,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    message_id TEXT REFERENCES messages(id) ON DELETE CASCADE,
    tool_name TEXT NOT NULL,
    ok INTEGER NOT NULL,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    output_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    id TEXT PRIMARY KEY,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    message_id TEXT REFERENCES messages(id) ON DELETE CASCADE,
    score REAL NOT NULL,
    grade TEXT NOT NULL,
    checks_json TEXT NOT NULL DEFAULT '{}',
    notes_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_artifacts_conv ON artifacts(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_docs_conv ON documents(conversation_id);
CREATE INDEX IF NOT EXISTS idx_eval_msg ON evaluations(message_id);
CREATE INDEX IF NOT EXISTS idx_tool_msg ON tool_runs(message_id);
"""


class AVSAIDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.executescript(SCHEMA_SQL)
        self._seed_builtin_prompts()

    def _seed_builtin_prompts(self) -> None:
        from .prompts import DEFAULT_PROMPT_TEMPLATES, template_hash

        now = utc_now()
        with self._conn() as conn:
            for item in DEFAULT_PROMPT_TEMPLATES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO prompts
                        (id, slug, title, category, template, version, sha256, is_builtin, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, 1, ?, ?)
                    """,
                    (
                        new_id("prm"), item["slug"], item["title"], item["category"],
                        item["template"], template_hash(item["template"]), now, now,
                    ),
                )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    # ---- Folders ----
    def create_folder(self, name: str) -> dict[str, Any]:
        fid = new_id("fld")
        now = utc_now()
        with self._conn() as conn:
            conn.execute("INSERT INTO folders (id, name, created_at) VALUES (?, ?, ?)", (fid, name.strip(), now))
        return {"id": fid, "name": name.strip(), "created_at": now}

    def list_folders(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM folders ORDER BY name ASC").fetchall()
        return [dict(r) for r in rows]

    def delete_folder(self, folder_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
        return cur.rowcount > 0

    # ---- Conversations ----
    def create_conversation(
        self,
        title: str = "New Chat",
        persona_id: str = "general",
        provider: str = "offline",
        model: str = "avsai-local-v1",
        folder_id: str | None = None,
        custom_system_prompt: str = "",
    ) -> dict[str, Any]:
        cid = new_id("conv")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO conversations
                    (id, title, folder_id, persona_id, custom_system_prompt, provider, model, pinned, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (cid, title, folder_id, persona_id, custom_system_prompt, provider, model, now, now),
            )
        return self.get_conversation(cid)  # type: ignore[return-value]

    def list_conversations(self, search: str = "", folder_id: str | None = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if search.strip():
            clauses.append("(c.title LIKE ? OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.content LIKE ?))")
            like = f"%{search.strip()}%"
            params.extend([like, like])
        if folder_id:
            clauses.append("c.folder_id = ?")
            params.append(folder_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT c.*,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                   (SELECT COUNT(*) FROM artifacts a WHERE a.conversation_id = c.id) AS artifact_count
            FROM conversations c
            {where}
            ORDER BY c.pinned DESC, c.updated_at DESC
        """
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_conversation(self, conv_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        return dict(row) if row else None

    def get_full_conversation(self, conv_id: str) -> dict[str, Any] | None:
        conv = self.get_conversation(conv_id)
        if not conv:
            return None
        conv["messages"] = self.list_messages(conv_id)
        conv["artifacts"] = self.list_artifacts(conv_id)
        conv["documents"] = self.list_documents(conv_id)
        return conv

    def update_conversation(self, conv_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"title", "folder_id", "persona_id", "custom_system_prompt", "provider", "model", "pinned"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_conversation(conv_id)
        updates["updated_at"] = utc_now()
        cols = ", ".join(f"{k} = ?" for k in updates)
        with self._conn() as conn:
            conn.execute(f"UPDATE conversations SET {cols} WHERE id = ?", [*updates.values(), conv_id])
        return self.get_conversation(conv_id)

    def delete_conversation(self, conv_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
        return cur.rowcount > 0

    def fork_conversation(self, conv_id: str, up_to_message_id: str | None = None) -> dict[str, Any] | None:
        src = self.get_conversation(conv_id)
        if not src:
            return None
        msgs = self.list_messages(conv_id)
        subset: list[dict[str, Any]] = []
        for m in msgs:
            subset.append(m)
            if up_to_message_id and m["id"] == up_to_message_id:
                break
        branch = self.create_conversation(
            title=f"{src['title']} (Branch)",
            persona_id=src["persona_id"],
            provider=src["provider"],
            model=src["model"],
            folder_id=src["folder_id"],
            custom_system_prompt=src.get("custom_system_prompt", ""),
        )
        for m in subset:
            self.add_message(
                conversation_id=branch["id"],
                role=m["role"],
                content=m["content"],
                citations=m["citations"],
                warnings=m["warnings"],
                provider=m.get("provider"),
                model=m.get("model"),
                input_tokens=m.get("input_tokens", 0),
                output_tokens=m.get("output_tokens", 0),
                latency_ms=m.get("latency_ms", 0.0),
                cost_usd=m.get("cost_usd", 0.0),
            )
        return self.get_full_conversation(branch["id"])

    # ---- Messages ----
    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        citations: list[dict[str, Any]] | None = None,
        warnings: list[str] | None = None,
        provider: str | None = None,
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        latency_ms: float = 0.0,
        cost_usd: float = 0.0,
    ) -> dict[str, Any]:
        mid = new_id("msg")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO messages
                    (id, conversation_id, role, content, citations_json, warnings_json,
                     provider, model, input_tokens, output_tokens, latency_ms, cost_usd, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid, conversation_id, role, content,
                    json.dumps(citations or []), json.dumps(warnings or []),
                    provider, model, input_tokens, output_tokens, latency_ms, cost_usd, now,
                ),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
        return {
            "id": mid,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "citations": citations or [],
            "warnings": warnings or [],
            "provider": provider,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": latency_ms,
            "cost_usd": cost_usd,
            "feedback": None,
            "created_at": now,
        }

    def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY rowid ASC", (conversation_id,)
            ).fetchall()
            eval_rows = conn.execute(
                "SELECT message_id, score, grade, checks_json, notes_json FROM evaluations WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchall()
            tool_rows = conn.execute(
                "SELECT message_id, tool_name, ok, duration_ms, output_json FROM tool_runs WHERE conversation_id = ? ORDER BY rowid ASC",
                (conversation_id,),
            ).fetchall()

        eval_map = {
            r["message_id"]: {
                "score": r["score"],
                "grade": r["grade"],
                "checks": json.loads(r["checks_json"]),
                "notes": json.loads(r["notes_json"]),
            }
            for r in eval_rows
        }
        tool_map: dict[str, list[dict[str, Any]]] = {}
        for r in tool_rows:
            tool_map.setdefault(r["message_id"], []).append(
                {
                    "tool": r["tool_name"],
                    "ok": bool(r["ok"]),
                    "duration_ms": r["duration_ms"],
                    "output": json.loads(r["output_json"]),
                }
            )

        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["citations"] = json.loads(item.pop("citations_json", "[]"))
            item["warnings"] = json.loads(item.pop("warnings_json", "[]"))
            item["quality"] = eval_map.get(item["id"])
            item["tool_runs"] = tool_map.get(item["id"], [])
            out.append(item)
        return out

    def delete_messages_from(self, conversation_id: str, message_id: str) -> None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT rowid FROM messages WHERE id = ? AND conversation_id = ?", (message_id, conversation_id)
            ).fetchone()
            if row:
                conn.execute("DELETE FROM messages WHERE conversation_id = ? AND rowid >= ?", (conversation_id, row["rowid"]))

    def set_feedback(self, message_id: str, rating: int) -> bool:
        with self._conn() as conn:
            cur = conn.execute("UPDATE messages SET feedback = ? WHERE id = ?", (rating, message_id))
        return cur.rowcount > 0

    # ---- Artifacts ----
    def add_artifact(
        self,
        conversation_id: str,
        message_id: str | None,
        title: str,
        kind: str,
        language: str,
        content: str,
    ) -> dict[str, Any]:
        aid = new_id("art")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO artifacts (id, conversation_id, message_id, title, kind, language, content, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, conversation_id, message_id, title, kind, language, content, now),
            )
        return {
            "id": aid, "conversation_id": conversation_id, "message_id": message_id,
            "title": title, "kind": kind, "language": language, "content": content, "created_at": now,
        }

    def list_artifacts(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE conversation_id = ? ORDER BY rowid DESC", (conversation_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ---- Documents ----
    def add_document(
        self,
        filename: str,
        file_type: str,
        content: str,
        chunk_count: int,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        did = new_id("doc")
        now = utc_now()
        size_bytes = len(content.encode("utf-8"))
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO documents (id, conversation_id, filename, file_type, size_bytes, content, chunk_count, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (did, conversation_id, filename, file_type, size_bytes, content, chunk_count, now),
            )
        return {
            "id": did, "conversation_id": conversation_id, "filename": filename,
            "file_type": file_type, "size_bytes": size_bytes, "chunk_count": chunk_count, "created_at": now,
        }

    def list_documents(self, conversation_id: str | None = None, include_content: bool = False) -> list[dict[str, Any]]:
        cols = "*" if include_content else "id, conversation_id, filename, file_type, size_bytes, chunk_count, created_at"
        with self._conn() as conn:
            if conversation_id:
                rows = conn.execute(
                    f"SELECT {cols} FROM documents WHERE conversation_id = ? OR conversation_id IS NULL ORDER BY created_at DESC",
                    (conversation_id,),
                ).fetchall()
            else:
                rows = conn.execute(f"SELECT {cols} FROM documents ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def get_document(self, doc_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
        return dict(row) if row else None

    def delete_document(self, doc_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        return cur.rowcount > 0

    # ---- Memories (v2) ----
    def add_memory(
        self,
        content: str,
        category: str = "preference",
        source_conv_id: str | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        mid = new_id("mem")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO memories (id, content, category, source_conv_id, pinned, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mid, content.strip(), category, source_conv_id, 1 if pinned else 0, now),
            )
        return {
            "id": mid, "content": content.strip(), "category": category,
            "source_conv_id": source_conv_id, "pinned": 1 if pinned else 0, "created_at": now,
        }

    def list_memories(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM memories ORDER BY pinned DESC, created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def toggle_memory_pin(self, mem_id: str, pinned: bool) -> bool:
        with self._conn() as conn:
            cur = conn.execute("UPDATE memories SET pinned = ? WHERE id = ?", (1 if pinned else 0, mem_id))
        return cur.rowcount > 0

    def delete_memory(self, mem_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (mem_id,))
        return cur.rowcount > 0

    # ---- Prompts Library (v2) ----
    def list_prompts(self) -> list[dict[str, Any]]:
        from .prompts import extract_variables

        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM prompts ORDER BY is_builtin DESC, category ASC, title ASC").fetchall()
        return [{**dict(r), "variables": extract_variables(r["template"])} for r in rows]

    def create_prompt(self, title: str, category: str, template: str, slug: str | None = None) -> dict[str, Any]:
        from .prompts import extract_variables, template_hash

        pid = new_id("prm")
        now = utc_now()
        clean_slug = (slug or "".join(c if c.isalnum() else "_" for c in title.lower()).strip("_"))[:32] or pid
        with self._conn() as conn:
            # Ensure unique slug if duplicate title
            exists = conn.execute("SELECT 1 FROM prompts WHERE slug = ?", (clean_slug,)).fetchone()
            if exists:
                clean_slug = f"{clean_slug}_{pid[-4:]}"
            sha = template_hash(template)
            conn.execute(
                """
                INSERT INTO prompts (id, slug, title, category, template, version, sha256, is_builtin, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, 0, ?, ?)
                """,
                (pid, clean_slug, title.strip(), category.strip() or "Custom", template, sha, now, now),
            )
        return {
            "id": pid, "slug": clean_slug, "title": title.strip(), "category": category.strip() or "Custom",
            "template": template, "version": 1, "sha256": sha, "is_builtin": 0,
            "variables": extract_variables(template), "created_at": now, "updated_at": now,
        }

    def delete_prompt(self, prompt_id: str) -> bool:
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM prompts WHERE id = ? AND is_builtin = 0", (prompt_id,))
        return cur.rowcount > 0

    # ---- Tool Runs & Evaluations (v2) ----
    def add_tool_run(
        self,
        conversation_id: str,
        message_id: str,
        tool_name: str,
        ok: bool,
        duration_ms: float,
        output: dict[str, Any],
    ) -> dict[str, Any]:
        tid = new_id("tr")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO tool_runs (id, conversation_id, message_id, tool_name, ok, duration_ms, output_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (tid, conversation_id, message_id, tool_name, 1 if ok else 0, duration_ms, json.dumps(output), now),
            )
        return {"id": tid, "tool": tool_name, "ok": ok, "duration_ms": duration_ms, "output": output}

    def add_evaluation(
        self,
        conversation_id: str,
        message_id: str,
        score: float,
        grade: str,
        checks: dict[str, bool],
        notes: list[str],
    ) -> dict[str, Any]:
        eid = new_id("ev")
        now = utc_now()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO evaluations (id, conversation_id, message_id, score, grade, checks_json, notes_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (eid, conversation_id, message_id, score, grade, json.dumps(checks), json.dumps(notes), now),
            )
        return {"id": eid, "score": score, "grade": grade, "checks": checks, "notes": notes}

    # ---- Stats & System Evolution Analytics (v2) ----
    def get_stats(self) -> dict[str, Any]:
        with self._conn() as conn:
            convs = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            msgs = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            arts = conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
            docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            mems = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            prms = conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0]
            tools = conn.execute("SELECT COUNT(*) FROM tool_runs").fetchone()[0]
            toks = conn.execute("SELECT COALESCE(SUM(input_tokens + output_tokens), 0) FROM messages").fetchone()[0]
            cost = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM messages").fetchone()[0]
            pos = conn.execute("SELECT COUNT(*) FROM messages WHERE feedback = 1").fetchone()[0]
            neg = conn.execute("SELECT COUNT(*) FROM messages WHERE feedback = -1").fetchone()[0]
            avg_q = conn.execute("SELECT COALESCE(AVG(score), 0.0) FROM evaluations").fetchone()[0]
        return {
            "conversations": convs, "messages": msgs, "artifacts": arts, "documents": docs,
            "memories": mems, "prompts": prms, "tool_runs": tools,
            "total_tokens": int(toks), "total_cost_usd": round(float(cost), 6),
            "feedback_up": pos, "feedback_down": neg,
            "avg_quality_score": round(float(avg_q), 3),
        }

    def get_analytics(self) -> dict[str, Any]:
        with self._conn() as conn:
            by_tool = conn.execute(
                "SELECT tool_name, COUNT(*) AS runs, SUM(ok) AS ok_count, ROUND(AVG(duration_ms), 2) AS avg_ms "
                "FROM tool_runs GROUP BY tool_name ORDER BY runs DESC"
            ).fetchall()
            by_provider = conn.execute(
                "SELECT COALESCE(provider, 'offline') AS provider, COUNT(*) AS replies, "
                "ROUND(AVG(latency_ms), 1) AS avg_latency_ms, SUM(input_tokens + output_tokens) AS tokens, "
                "ROUND(SUM(cost_usd), 6) AS cost_usd "
                "FROM messages WHERE role = 'assistant' GROUP BY provider ORDER BY replies DESC"
            ).fetchall()
            by_grade = conn.execute(
                "SELECT grade, COUNT(*) AS count FROM evaluations GROUP BY grade ORDER BY grade ASC"
            ).fetchall()
            recent_evals = conn.execute(
                "SELECT e.grade, e.score, e.notes_json, e.created_at, m.model "
                "FROM evaluations e LEFT JOIN messages m ON m.id = e.message_id "
                "ORDER BY e.rowid DESC LIMIT 10"
            ).fetchall()
        return {
            "stats": self.get_stats(),
            "tool_breakdown": [dict(r) for r in by_tool],
            "provider_breakdown": [dict(r) for r in by_provider],
            "quality_grades": {r["grade"]: r["count"] for r in by_grade},
            "recent_evaluations": [
                {
                    "grade": r["grade"],
                    "score": r["score"],
                    "notes": json.loads(r["notes_json"]),
                    "model": r["model"],
                    "created_at": r["created_at"],
                }
                for r in recent_evals
            ],
        }
