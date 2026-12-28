"""ThreadingHTTPServer REST + SSE streaming API and safe static SPA server for AVSAI."""

from __future__ import annotations

import json
import mimetypes
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .config import MODEL_CATALOG, PERSONAS, Settings
from .providers import available_providers
from .rag import chunk_document
from .service import AVSAIService


def make_handler(service: AVSAIService):
    web_root = service.settings.web_dir.resolve()

    class AVSAIHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Quiet clean server logs

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _serve_static(self, rel_path: str) -> None:
            if rel_path in {"", "/"}:
                target = web_root / "index.html"
            else:
                target = (web_root / rel_path.lstrip("/")).resolve()
            # Prevent path traversal outside web/
            if web_root not in target.parents and target != web_root / "index.html":
                self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
                return
            if not target.is_file():
                target = web_root / "index.html"
            mime, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith("text/") or mime == "application/javascript" else (mime or "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json({"status": "ok", "app": "AVSAI", "version": __version__})
                return
            if path == "/api/config":
                self._send_json(
                    {
                        "app": "AVSAI",
                        "version": __version__,
                        "default_provider": service.settings.default_provider,
                        "providers": available_providers(service.settings),
                        "models": MODEL_CATALOG,
                        "personas": list(PERSONAS.values()),
                    }
                )
                return
            if path == "/api/stats":
                self._send_json(service.db.get_stats())
                return
            if path == "/api/analytics":
                self._send_json(service.db.get_analytics())
                return
            if path == "/api/memories":
                self._send_json({"memories": service.db.list_memories()})
                return
            if path == "/api/prompts":
                self._send_json({"prompts": service.db.list_prompts()})
                return
            if path == "/api/tools":
                self._send_json({"tools": service.toolbox.list_specs()})
                return
            if path == "/api/folders":
                self._send_json({"folders": service.db.list_folders()})
                return
            if path == "/api/conversations":
                q = qs.get("q", [""])[0]
                folder = qs.get("folder_id", [None])[0]
                self._send_json({"conversations": service.db.list_conversations(search=q, folder_id=folder)})
                return
            if path.startswith("/api/conversations/") and path.endswith("/export"):
                conv_id = path.split("/")[3]
                fmt = qs.get("format", ["md"])[0]
                exported = service.export_conversation(conv_id, fmt)
                if not exported:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                    return
                content, mime, filename = exported
                body = content.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path.startswith("/api/conversations/"):
                conv_id = path.split("/")[3]
                conv = service.db.get_full_conversation(conv_id)
                if not conv:
                    self._send_json({"error": "Conversation not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(conv)
                return
            if path == "/api/documents":
                conv_id = qs.get("conversation_id", [None])[0]
                self._send_json({"documents": service.db.list_documents(conv_id)})
                return

            self._serve_static(path)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json()
            except json.JSONDecodeError:
                self._send_json({"error": "Invalid JSON body"}, HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/conversations":
                conv = service.db.create_conversation(
                    title=body.get("title", "New Chat"),
                    persona_id=body.get("persona_id", "general"),
                    provider=body.get("provider", service.settings.default_provider),
                    model=body.get("model", MODEL_CATALOG.get(service.settings.default_provider, MODEL_CATALOG["offline"])[0]["id"]),
                    folder_id=body.get("folder_id"),
                    custom_system_prompt=body.get("custom_system_prompt", ""),
                )
                self._send_json(conv, HTTPStatus.CREATED)
                return

            if path.startswith("/api/conversations/") and path.endswith("/fork"):
                conv_id = path.split("/")[3]
                forked = service.db.fork_conversation(conv_id, body.get("message_id"))
                if not forked:
                    self._send_json({"error": "Conversation not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(forked, HTTPStatus.CREATED)
                return

            if path == "/api/folders":
                name = str(body.get("name", "")).strip()
                if not name:
                    self._send_json({"error": "Folder name required"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json(service.db.create_folder(name), HTTPStatus.CREATED)
                return

            if path == "/api/memories":
                content = str(body.get("content", "")).strip()
                if not content:
                    self._send_json({"error": "Memory content required"}, HTTPStatus.BAD_REQUEST)
                    return
                mem = service.db.add_memory(
                    content=content,
                    category=str(body.get("category", "preference")),
                    source_conv_id=body.get("source_conv_id"),
                    pinned=bool(body.get("pinned", False)),
                )
                self._send_json(mem, HTTPStatus.CREATED)
                return

            if path == "/api/prompts":
                title = str(body.get("title", "")).strip()
                template = str(body.get("template", "")).strip()
                if not title or not template:
                    self._send_json({"error": "title and template are required"}, HTTPStatus.BAD_REQUEST)
                    return
                prm = service.db.create_prompt(
                    title=title,
                    category=str(body.get("category", "Custom")),
                    template=template,
                )
                self._send_json(prm, HTTPStatus.CREATED)
                return

            if path == "/api/tools/execute":
                tool_name = str(body.get("tool", "")).strip()
                args = body.get("args", {})
                if not isinstance(args, dict):
                    self._send_json({"error": "args must be an object"}, HTTPStatus.BAD_REQUEST)
                    return
                res = service.toolbox.execute(tool_name, **args)
                self._send_json(res)
                return

            if path == "/api/documents":
                filename = str(body.get("filename", "untitled.txt")).strip()
                content = str(body.get("content", ""))
                if not content.strip():
                    self._send_json({"error": "Document content is empty"}, HTTPStatus.BAD_REQUEST)
                    return
                ext = Path(filename).suffix.lower().lstrip(".") or "txt"
                chunks = chunk_document("tmp", filename, content)
                doc = service.db.add_document(
                    filename=filename,
                    file_type=ext,
                    content=content,
                    chunk_count=len(chunks),
                    conversation_id=body.get("conversation_id"),
                )
                self._send_json(doc, HTTPStatus.CREATED)
                return

            if path.startswith("/api/messages/") and path.endswith("/feedback"):
                msg_id = path.split("/")[3]
                rating = int(body.get("rating", 0))
                if rating not in {-1, 1}:
                    self._send_json({"error": "rating must be 1 or -1"}, HTTPStatus.BAD_REQUEST)
                    return
                ok = service.db.set_feedback(msg_id, rating)
                self._send_json({"ok": ok})
                return

            if path == "/api/chat/stream":
                msg = str(body.get("message", "")).strip()
                if not msg:
                    self._send_json({"error": "Message cannot be empty"}, HTTPStatus.BAD_REQUEST)
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    for event, payload in service.stream_chat(
                        conversation_id=body.get("conversation_id"),
                        user_message=msg,
                        provider=body.get("provider"),
                        model=body.get("model"),
                        persona_id=body.get("persona_id"),
                        temperature=float(body.get("temperature", 0.4)),
                        redact_pii=bool(body.get("redact_pii", False)),
                        agent_mode=bool(body.get("agent_mode", True)),
                        edit_from_message_id=body.get("edit_from_message_id"),
                    ):
                        frame = f"event: {event}\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                        self.wfile.write(frame)
                        self.wfile.flush()
                except Exception as exc:  # noqa: BLE001
                    err_frame = f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n".encode("utf-8")
                    self.wfile.write(err_frame)
                    self.wfile.flush()
                return

            if path == "/api/settings/keys":
                # Runtime-only session key update (never written to DB or logged)
                if "openai_api_key" in body:
                    service.settings.openai_api_key = str(body["openai_api_key"]).strip()
                if "anthropic_api_key" in body:
                    service.settings.anthropic_api_key = str(body["anthropic_api_key"]).strip()
                if "gemini_api_key" in body:
                    service.settings.gemini_api_key = str(body["gemini_api_key"]).strip()
                if "ollama_base_url" in body and body["ollama_base_url"]:
                    service.settings.ollama_base_url = str(body["ollama_base_url"]).strip()
                self._send_json({"ok": True, "providers": available_providers(service.settings)})
                return

            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_PATCH(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/memories/"):
                mem_id = path.split("/")[3]
                body = self._read_json()
                ok = service.db.toggle_memory_pin(mem_id, bool(body.get("pinned", False)))
                self._send_json({"ok": ok})
                return
            if path.startswith("/api/conversations/"):
                conv_id = path.split("/")[3]
                body = self._read_json()
                updated = service.db.update_conversation(conv_id, **body)
                if not updated:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json(updated)
                return
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if path.startswith("/api/memories/"):
                ok = service.db.delete_memory(path.split("/")[3])
                self._send_json({"ok": ok})
                return
            if path.startswith("/api/prompts/"):
                ok = service.db.delete_prompt(path.split("/")[3])
                self._send_json({"ok": ok})
                return
            if path.startswith("/api/conversations/"):
                ok = service.db.delete_conversation(path.split("/")[3])
                self._send_json({"ok": ok})
                return
            if path.startswith("/api/documents/"):
                ok = service.db.delete_document(path.split("/")[3])
                self._send_json({"ok": ok})
                return
            if path.startswith("/api/folders/"):
                ok = service.db.delete_folder(path.split("/")[3])
                self._send_json({"ok": ok})
                return
            self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    return AVSAIHandler


def create_server(settings: Settings) -> tuple[ThreadingHTTPServer, AVSAIService]:
    service = AVSAIService(settings)
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(service))
    return server, service


def run_server(settings: Settings) -> None:
    server, _ = create_server(settings)
    url = f"http://{settings.host}:{settings.port}"
    print(f"AVSAI v{__version__} running at {url}  (Press Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down AVSAI...")
    finally:
        server.server_close()
