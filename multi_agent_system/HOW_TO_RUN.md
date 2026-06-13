# How To Run This Project

## What You Need (Before Starting)
- Docker Desktop installed (docker.com/products/docker-desktop)
- That's it — everything else runs inside Docker

---

## Step 1 — Fill credentials.env

Open `credentials.env` (in the `multi_agent_system/` folder) and fill these values:

| Variable | Where To Get It | Required? |
|---|---|---|
| `OPENAI_API_KEY` | platform.openai.com → API Keys → Create new secret key | **YES** |
| `LANGCHAIN_API_KEY` | smith.langchain.com → free account → Settings → API Keys | Optional |
| Everything else | Already set correctly for local Docker | No changes needed |

---

## Step 2 — Start the Project

Run from inside the `multi_agent_system/` directory:

```bash
docker-compose -f docker/docker-compose.yml up --build
```

Wait ~2 minutes for the first build (downloads Python packages + Docker images).

On subsequent starts:

```bash
docker-compose -f docker/docker-compose.yml up
```

---

## Step 3 — Test It's Working

```bash
curl -X POST http://localhost:8000/api/v1/task \
  -H "Content-Type: application/json" \
  -d '{"task": "Write a Python function to sort a list of dictionaries by a key"}'
```

Expected response:
```json
{
  "session_id": "...",
  "status": "approved",
  "final_output": "# Task Completed\n...",
  "thought_trace": [...],
  "tool_calls": [...],
  "iterations": 1,
  "errors": []
}
```

---

## Step 4 — Retrieve a Past Result

```bash
curl http://localhost:8000/api/v1/task/<session_id>
```

Replace `<session_id>` with the value returned in Step 3.

---

## Step 5 — Watch Real-Time Streaming (WebSocket)

Open your browser console (F12 → Console) and run:

```javascript
const ws = new WebSocket("ws://localhost:8000/api/v1/task/stream");
ws.onmessage = (e) => console.log(JSON.parse(e.data));
ws.onopen = () => ws.send(JSON.stringify({task: "Build a REST API in FastAPI"}));
```

You will see thought trace messages stream in real time as each agent executes.

---

## Step 6 — View Dashboards

| Dashboard | URL | Login |
|---|---|---|
| API docs (Swagger) | http://localhost:8000/docs | none |
| API docs (ReDoc) | http://localhost:8000/redoc | none |
| Prometheus metrics | http://localhost:9090 | none |
| Grafana dashboards | http://localhost:3000 | admin / admin |

**Add a Grafana data source:**
1. Open http://localhost:3000 → Login (admin/admin)
2. Configuration → Data Sources → Add data source
3. Select Prometheus → URL: `http://prometheus:9090` → Save & Test

---

## Run Tests (No Credentials Needed)

All tests are fully mocked — no OpenAI key needed:

```bash
# From inside multi_agent_system/
pip install -r requirements.txt
pytest tests/ -v
```

Or run a specific test file:

```bash
pytest tests/test_agents.py -v
pytest tests/test_memory.py -v
pytest tests/test_api.py -v
pytest tests/test_pipeline.py -v
```

---

## Stop the Project

```bash
docker-compose -f docker/docker-compose.yml down
```

To also remove all stored data (Redis, FAISS, Prometheus, Grafana):

```bash
docker-compose -f docker/docker-compose.yml down -v
```

---

## Common Errors

| Error | Cause | Fix |
|---|---|---|
| `401 Unauthorized` from OpenAI | Wrong or missing API key | Open `credentials.env`, set `OPENAI_API_KEY` |
| `Redis connection refused` | Docker not running | Run `docker-compose up` |
| `FAISS index not found` | First run (expected) | Auto-created on first `add_memory` call |
| `Port 8000 already in use` | Another app on the port | Change `API_PORT` in `credentials.env` + update compose ports |
| `ModuleNotFoundError` | Wrong working directory | `cd multi_agent_system` before running pytest |
| `Configuration error — Missing env var` | `.env` file not found | Run commands from inside `multi_agent_system/` |

---

## Project File Layout

```
multi_agent_system/
├── credentials.env          ← Fill this before running
├── agents/                  ← Planner, Researcher, Coder, Reviewer
├── graph/                   ← LangGraph pipeline + shared state
├── memory/                  ← Redis (short-term) + FAISS (long-term)
├── tools/                   ← Web search, code executor, file reader
├── api/                     ← FastAPI app, routes, schemas
├── monitoring/              ← Prometheus metrics
├── config/                  ← Settings loader
├── tests/                   ← Fully mocked test suite
├── docker/                  ← Dockerfile, docker-compose.yml, prometheus.yml
├── requirements.txt
├── HOW_TO_RUN.md            ← This file
└── README.md
```
