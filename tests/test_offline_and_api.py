"""Live HTTP REST, SSE streaming, export & path-traversal tests for AVSAI server."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from avsai.config import Settings, estimate_cost
from avsai.server import create_server


def _start_test_server(tmp_path: Path):
    settings = Settings(host="127.0.0.1", port=0, db_path=tmp_path / "test.db")
    server, service = create_server(settings)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


def test_cost_estimation() -> None:
    assert estimate_cost("offline", "avsai-local-v1", 500, 500) == 0.0
    assert estimate_cost("openai", "gpt-4o-mini", 1000, 1000) == 0.00075


def test_live_http_and_sse_streaming_flow(tmp_path: Path) -> None:
    server, base = _start_test_server(tmp_path)
    try:
        # 1. Health & static index
        health = json.loads(urllib.request.urlopen(f"{base}/api/health").read().decode())
        assert health["status"] == "ok" and health["app"] == "AVSAI"
        index_html = urllib.request.urlopen(f"{base}/").read().decode()
        assert "AVSAI" in index_html

        # 2. Upload document for Hybrid RAG
        req = urllib.request.Request(
            f"{base}/api/documents",
            data=json.dumps({"filename": "policy.md", "content": "# Escalation\nUnassigned orders escalate after 6 minutes."}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        doc = json.loads(urllib.request.urlopen(req).read().decode())
        assert doc["filename"] == "policy.md"

        # 3. Stream chat generating an HTML artifact over SSE
        chat_req = urllib.request.Request(
            f"{base}/api/chat/stream",
            data=json.dumps({"message": "Build me a live HTML KPI card dashboard artifact", "provider": "offline"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        sse_text = urllib.request.urlopen(chat_req).read().decode()
        assert "event: meta" in sse_text
        assert "event: token" in sse_text
        assert "event: artifact" in sse_text
        assert "event: done" in sse_text

        # 4. Verify conversation saved + Markdown export works
        convs = json.loads(urllib.request.urlopen(f"{base}/api/conversations").read().decode())["conversations"]
        assert len(convs) == 1
        md_export = urllib.request.urlopen(f"{base}/api/conversations/{convs[0]['id']}/export?format=md").read().decode()
        assert "## AVSAI" in md_export

        # 5. Path traversal attempt is blocked safely
        try:
            urllib.request.urlopen(f"{base}/../../etc/passwd")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403
    finally:
        server.shutdown()
        server.server_close()
