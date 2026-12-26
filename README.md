# AVSAI — Full-Stack AI Assistant Workspace (ChatGPT & Claude Style)

> **AVSAI** (Ashutosh Vikram Singh AI) is a full-stack, self-hosted conversational AI workspace inspired by **ChatGPT** and **Claude Artifacts** — featuring real **SSE token streaming**, **multi-provider LLM support** (OpenAI, Anthropic Claude, Google Gemini, Ollama, plus a **zero-key Smart Offline Engine**), **persistent SQLite chat history**, **folders & search**, **per-chat Hybrid RAG document upload**, **pandas CSV analysis**, **live Artifacts side panel**, **branching/forking**, **personas**, **token/cost tracking**, and **Markdown/JSON export**.

## Architecture

```mermaid
flowchart LR
    UI["AVSAI Web SPA<br/>(Chat + Artifacts + Settings)"] <-->|"REST + SSE Streaming"| API["Python ThreadingHTTPServer<br/>(avsai/server.py)"]
    API --> SVC["Chat Orchestrator<br/>(avsai/service.py)"]
    SVC --> DB[("SQLite Store<br/>Chats, Messages, Artifacts, Docs")]
    SVC --> RAG["Hybrid RAG Engine<br/>(BM25 + TF-IDF RRF)"]
    SVC --> DT["Data & File Tools<br/>(CSV Profiler + Artifact Extractor)"]
    SVC --> GRD["Guardrails<br/>(PII Redaction & Injection Scan)"]
    SVC --> PRV{"LLM Provider Gateway"}
    PRV --> OAI["OpenAI API"]
    PRV --> ANT["Anthropic Claude API"]
    PRV --> GEM["Google Gemini API"]
    PRV --> OLL["Ollama (Local)"]
    PRV --> OFF["Smart Offline Engine<br/>(Zero API Keys)"]
```

## Key Features

- **ChatGPT & Claude-Grade UI (`web/`):**
  - Sleek **dark & light themes** with persistent preference.
  - **Sidebar:** New chat, search conversations, project folders, pinned chats, rename/delete, and usage telemetry (tokens & estimated cost).
  - **Streaming Responses:** Real-time **Server-Sent Events (SSE)** word-by-word rendering with stop-generation control.
  - **Artifacts / Canvas Side Panel:** Automatically extracts code blocks, HTML/SVG previews, JSON specs, and Markdown docs into a live side drawer with **Preview / Code / Copy / Download** tabs (sandboxed `iframe` preview for HTML/SVG).
  - **Message Controls:** Edit & resend, regenerate, **fork/branch conversation** from any message, copy Markdown, thumbs-up/down feedback, and per-message latency/token/cost badges.
- **Built-In Knowledge Base & File Analysis:**
  - Upload **`.txt`, `.md`, `.csv`, `.json`, `.py`, `.sql`** files directly inside a chat.
  - **Hybrid RAG (Okapi BM25 + Cosine Vector RRF):** Automatically grounds responses with clickable source citations from uploaded documents.
  - **CSV Analytics:** Computes shape, column types, missing values, summary stats, and numeric outliers via **pandas** right inside the chat!
- **Multi-Provider LLM Gateway (`avsai/providers.py`):**
  - Drop-in support (pure stdlib `urllib`, zero bloated SDK conflicts!) for **OpenAI**, **Anthropic Claude**, **Google Gemini**, and **Ollama**.
  - Works **100% offline with zero API keys** via the Smart Offline Engine (`avsai/offline_brain.py`), which executes real Hybrid RAG lookup, pandas CSV profiling, SQL/Python/HTML Artifact generation, and structured reviews.
- **Personas / System Prompts:** `General Assistant`, `Gen AI Engineer`, `SQL & Analytics Expert`, `Code Reviewer`, `AI Evaluator / Red-Teamer`, plus custom system prompts.
- **Guardrails (`avsai/guardrails.py`):** Optional PII auto-redaction (email, phone, PAN, API keys) and prompt-injection flagging before calling external LLMs.
- **Export & Portability:** Export any conversation cleanly to **Markdown** or **JSON**.

## Quickstart (Zero API Keys Required)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Launch AVSAI workspace (opens on http://127.0.0.1:8787)
python3 app.py

# Run full pytest suite
pytest -v
```

### Connecting Live LLM APIs

1. Copy `.env.example` to `.env` (or configure keys right in the UI **Settings** modal — keys are stored locally in environment variables / session config and never logged).
2. Set `DEFAULT_PROVIDER` to `openai`, `anthropic`, `gemini`, `ollama`, or `offline`.

### Docker

```bash
docker compose up --build
```

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/health` | Health status, active providers, version |
| `GET` | `/api/config` | Personas, model catalog, provider availability |
| `GET/POST` | `/api/conversations` | List/search or create conversations |
| `GET/PATCH/DELETE` | `/api/conversations/{id}` | Load full thread, rename/pin/folder, or delete |
| `POST` | `/api/conversations/{id}/fork` | Branch a conversation at a chosen message |
| `GET` | `/api/conversations/{id}/export?format=md|json` | Export thread as Markdown or JSON |
| `POST` | `/api/chat/stream` | Stream assistant reply via **SSE** (`meta`, `token`, `artifact`, `done`) |
| `POST` | `/api/messages/{id}/feedback` | Record thumbs-up (`1`) / thumbs-down (`-1`) |
| `POST` | `/api/documents` | Upload & index a document or CSV for RAG/analytics |
| `GET/DELETE` | `/api/documents/{id}` | List or delete uploaded documents |
| `GET/POST` | `/api/folders` | Manage sidebar project folders |
| `GET` | `/api/stats` | Aggregate tokens, estimated cost, chats, feedback |

## Project Structure

```text
07_AVSAI/
├── app.py                   # Entry point
├── avsai/
│   ├── config.py            # Settings, personas, model pricing catalog
│   ├── db.py                # SQLite schema & CRUD repository
│   ├── rag.py               # Hybrid BM25 + TF-IDF RRF document retriever
│   ├── data_tools.py        # pandas CSV profiler & Artifact extractor
│   ├── guardrails.py        # PII redactor & prompt-injection scanner
│   ├── providers.py         # OpenAI, Anthropic, Gemini, Ollama HTTP adapters
│   ├── offline_brain.py     # Zero-key intelligent engine (RAG + CSV + Artifacts)
│   ├── service.py           # Turn orchestration, streaming, cost & export
│   └── server.py            # ThreadingHTTPServer REST + SSE + SPA host
├── web/
│   ├── index.html           # ChatGPT / Claude inspired workspace shell
│   ├── styles.css           # Dark/light polished theme system
│   └── app.js               # Reactive SPA, SSE client, XSS-safe Markdown & live Artifacts
├── tests/                   # Unit & live HTTP/SSE integration tests
├── Dockerfile
├── docker-compose.yml
├── Makefile
├── pyproject.toml
└── .github/workflows/ci.yml
```

## Author

**Ashutosh Vikram Singh** — Generative AI Engineer  
[LinkedIn](https://www.linkedin.com/in/ashuviksin/) · [GitHub](https://github.com/ashuviksin) · ashuviksin@gmail.com
