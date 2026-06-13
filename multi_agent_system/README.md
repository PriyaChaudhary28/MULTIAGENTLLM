# Multi-Agent LLM Orchestration System

## What This Does

A pipeline of 4 AI agents that collaborate to solve complex software engineering tasks end-to-end:

```
Planner → Researcher → Coder → Reviewer
                          ↑         |
                          |_NEEDS_REVISION (self-correction loop)
                                    |
                                 APPROVED → Done
```

---

## Architecture

```
User Task → FastAPI (REST / WebSocket)
                └── LangGraph Pipeline
                        ├── Planner Agent (GPT-4o)
                        │     - Breaks task into ordered subtasks
                        │     - Retrieves past context from FAISS
                        │
                        ├── Researcher Agent (GPT-4o + DuckDuckGo)
                        │     - Searches web for each subtask
                        │     - Synthesises technical summaries
                        │     - Stores results in Redis (TTL 1h)
                        │
                        ├── Coder Agent (GPT-4o + Sandboxed Executor)
                        │     - Generates Python code
                        │     - Runs code in isolated subprocess
                        │     - Self-corrects on failure (up to N loops)
                        │
                        └── Reviewer Agent (GPT-4o)
                              - Reviews correctness, security, quality
                              - APPROVED → saves to FAISS, returns result
                              - NEEDS_REVISION → routes back to Coder

Memory Layer:
  Redis   → short-term session memory (TTL per key)
  FAISS   → long-term vector memory (persisted to disk)

Observability:
  Prometheus → agent latency, token usage, pipeline runs, WS connections
  Grafana    → pre-wired to scrape Prometheus
```

---

## Key Features

| Feature | Description |
|---|---|
| Self-correction loops | Coder retries automatically on execution failure |
| Cross-session memory | Agents recall past approved solutions via FAISS |
| Real-time streaming | WebSocket endpoint streams thought trace as pipeline runs |
| Full observability | Prometheus histograms + counters for every agent and memory op |
| Zero credentials in code | All secrets in one file: `credentials.env` |
| Fully mocked tests | pytest suite passes with zero real credentials |

---

## Quick Start

See [HOW_TO_RUN.md](HOW_TO_RUN.md) for the complete setup guide.

**TL;DR:**
1. Fill `OPENAI_API_KEY` in `credentials.env`
2. `docker-compose -f docker/docker-compose.yml up --build`
3. POST to `http://localhost:8000/api/v1/task`

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/task` | Submit a task, run the full pipeline |
| GET | `/api/v1/task/{session_id}` | Retrieve past session result |
| WS | `/api/v1/task/stream` | Real-time streaming via WebSocket |
| GET | `/api/v1/health` | Service health + Redis + FAISS status |
| GET | `/docs` | Swagger UI |

---

## Prometheus Metrics

| Metric | Type | Labels |
|---|---|---|
| `agent_latency_seconds` | Histogram | `agent` |
| `agent_tokens_used_total` | Counter | `agent` |
| `pipeline_runs_total` | Counter | `status` |
| `active_websocket_connections` | Gauge | — |
| `self_correction_loops` | Histogram | `agent` |
| `memory_operations_total` | Counter | `type`, `store` |

---

## Stack

| Layer | Technology |
|---|---|
| Agents / Orchestration | LangGraph, LangChain, GPT-4o |
| API | FastAPI, Uvicorn, WebSockets |
| Short-term memory | Redis 7 |
| Long-term memory | FAISS + OpenAI Embeddings |
| Web search | DuckDuckGo (no API key) |
| Code execution | Sandboxed subprocess (30s timeout) |
| Monitoring | Prometheus + Grafana |
| Containerisation | Docker, Docker Compose |
| Testing | pytest, pytest-asyncio, httpx |

---

## Security Notes

- Code execution sandbox blocks dangerous imports (`os.system`, `subprocess`, `eval`, `exec`, etc.)
- All credentials are loaded from environment variables — never hardcoded
- Non-root Docker user (`appuser`)
- CORS is open for development — restrict `allow_origins` in production
- Global FastAPI exception handler never leaks stack traces to clients
- File reader enforces 1 MB limit and allowed extensions only
