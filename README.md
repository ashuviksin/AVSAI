# AVSAI v2.0 — Modular AI Operating System & Assistant Workspace

> **AVSAI v2.0** (Ashutosh Vikram Singh AI) evolves from a ChatGPT/Claude-style chat app into a **full modular AI operating system** — featuring the ultra-luxury **Obsidian Noir** theme, **Persistent Long-Term Memory** (`avsai/memory.py`), **Agent Mode Safe Tool Calling** (`avsai/tools.py`), **Context Window Budgeting & Compression** (`avsai/context.py`), **Versioned `/` Slash Prompt Library** (`avsai/prompts.py`), **Automated Response Quality Scoring** (`avsai/evaluator.py`), **System Evolution Analytics**, real **SSE token streaming**, **Hybrid RAG uploads**, **pandas CSV profiling**, **live Artifacts**, and **multi-provider LLMs** (OpenAI, Anthropic Claude, Google Gemini, Ollama + zero-key local mode).

## What Evolved in v2.0

| Module | File | Capabilities |
|---|---|---|
| **M1 · Persistent Long-Term Memory** | `avsai/memory.py` | Auto-captures explicit facts/preferences (`"Remember I prefer…"`, `"My city is…"`), dedupes in SQLite, pins instructions, recalls via TF-IDF cosine |
| **M2 · Safe Tool Calling (Agent Mode)** | `avsai/tools.py` | `safe_math_eval` (Python AST, zero `eval()`), `sql_safety_audit` (read-only/DML/comment firewall), `csv_profiler` (pandas), `hybrid_rag_search` — live `event: tool` SSE pills |
| **M3 · Context Window Manager** | `avsai/context.py` | Model-aware token budgets (`CTX %` live pill), layered system prompt assembly, extractive summarization of older turns on long threads |
| **M4 · Versioned Prompt Library** | `avsai/prompts.py` | 5 built-in + custom SQLite templates with `{{variable}}` extraction, SHA-256 hashes, and instant **`/` slash-command** autocomplete |
| **M5 · Quality Evaluator & Analytics** | `avsai/evaluator.py` | Automatic per-turn scoring (`pii_clean`, `citations_present`, `numeric_grounded`, `substantial`, `latency_sla`, `tools_ok`) → `Q:A..D` badge + **▲ Evolution** modal |
| **M6 · Obsidian Noir Theme** | `web/` | Deep matte obsidian `#0A0A0C`, smoked charcoal `#121216`, champagne gold `#D4AF37`/`#C9A96E`, platinum `#E5E5EA`, muted non-neon syntax highlighting, outer-edge SVG light rays & gold dust |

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
