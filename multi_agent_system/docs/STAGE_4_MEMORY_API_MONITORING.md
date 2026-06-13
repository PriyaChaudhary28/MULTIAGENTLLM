# Stage 4 — Memory, API & Monitoring

```
┌─────────────────────────────────────────────────────────────────────┐
│  WHAT'S IN THIS FILE                                                │
│                                                                     │
│  1. Redis short-term memory — what it stores, why, alternatives     │
│  2. FAISS long-term vector memory — embeddings explained simply     │
│  3. FastAPI — every endpoint with example request/response          │
│  4. WebSocket — what it is and why we need it                       │
│  5. Prometheus monitoring — every metric explained                  │
│                                                                     │
│  READ TIME: ~30 minutes                                             │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Section 1: Redis — Short-Term Memory

### Simple Explanation

*Redis is like the agents' working desk. Everything currently being worked on is laid out on the desk — fast to grab, right in front of you. But when the workday ends (TTL expires), the desk gets cleared for the next task.*

Contrast this with a filing cabinet (FAISS): you put things away organised by topic, and they stay there indefinitely. But finding something in the cabinet takes longer than picking something off your desk.

### What is Redis, Actually?

**Simple**: Redis is a database that stores everything in RAM (the computer's fast working memory, not the hard drive). This makes it extremely fast — retrieving data takes less than 1 millisecond.

**Technical**: Redis (Remote Dictionary Server) is an in-memory key-value store that supports strings, lists, hashes, sets, and more. It supports atomic operations, Pub/Sub messaging, and TTL (expiry) on keys. We use `redis.asyncio` — the async version — so our FastAPI application never blocks while waiting for Redis.

### What Gets Stored in Redis

Every key follows this format: `session:{session_id}:{key_name}`

| Redis Key | Example | What's Stored | TTL | Why This TTL |
|---|---|---|---|---|
| `session:abc123:research` | `session:abc123:research` | Full research output from the Researcher agent | 1 hour | Research is session-specific and becomes stale; re-search if session is more than 1 hour old |
| `session:abc123:result` | `session:abc123:result` | Complete pipeline result (status, final_output, thought_trace, etc.) | 24 hours | Users may want to retrieve their result later; 24 hours is long enough for human timescales |

**Example value stored at `session:abc123:result`:**
```json
{
  "status": "approved",
  "final_output": "# Task Completed\n\n```python\ndef read_csv...\n```",
  "thought_trace": [
    {"agent": "planner", "thought": "Breaking into 5 steps", "timestamp": "..."},
    {"agent": "reviewer", "thought": "APPROVED", "timestamp": "..."}
  ],
  "tool_calls": [{"tool": "web_search", "input": "CSV pandas", "output": "5 results"}],
  "iteration": 2,
  "errors": []
}
```

### TTL — What It Is and Why It Matters

**Simple**: TTL (Time To Live) is like an expiry date on food. Set `TTL=3600` and Redis automatically deletes the key after 3600 seconds (1 hour). No manual cleanup needed.

**Technical**: Redis's `SETEX` command atomically sets a value and its TTL. When the TTL expires, Redis removes the key automatically. This prevents unbounded memory growth — without TTL, every session ever run would accumulate in Redis until the server runs out of RAM.

```python
# In redis_memory.py
await client.setex(redis_key, ttl, serialised)
#              key, seconds, value
```

### Redis Fallback — What Happens When Redis is Down

The system includes an in-memory Python dict fallback:

```python
# In redis_memory.py
_fallback: dict[str, dict[str, Any]] = {}

async def save_context(session_id, key, value, ttl=3600):
    client = await _get_client()
    if client:
        await client.setex(...)  # try Redis first
        return
    _fallback[...] = value  # Redis down → use in-memory dict
```

**Why this matters**: The system runs even if Redis is unavailable. You lose persistence across processes (in-memory dict lives only in the current Python process), but the pipeline still completes. This is critical for development environments where you might not always have Redis running.

### What Redis Is NOT Good For

1. **Searching by content**: `GET session:abc123:research` returns exactly that key. You cannot ask "find all sessions where we researched pandas". That's what FAISS is for.
2. **Persistence across crashes** (by default): If the Redis container restarts, all data is lost. We enable AOF (Append-Only File) persistence in `docker-compose.yml` (`--appendonly yes`) to mitigate this.
3. **Complex queries**: No joins, no filtering, no aggregation — it's a key-value store, not a SQL database.

### Alternatives to Redis

| Alternative | What It Is | Pros | Cons | When to Use |
|---|---|---|---|---|
| **Redis** (current) | In-memory key-value store | Sub-ms latency, TTL support, widely supported | Data lost on restart (without AOF), RAM-only | Default choice for session memory |
| **Python dict** | Plain in-process dictionary | Zero setup, zero dependencies | Lost on every restart, not shared between processes | Prototypes, tests, single-process local development |
| **Memcached** | Similar to Redis | Slightly simpler, multi-threaded | No persistence, fewer data types, no TTL on individual keys | When you need pure caching and nothing else |
| **DynamoDB** | AWS managed key-value | Fully persistent, scales infinitely, managed | Costs money, adds AWS dependency, 5–10ms latency | Production at scale on AWS |
| **SQLite** | File-based SQL database | Persistent, zero setup | Not async-native, no TTL, slower than Redis | Simple persistent storage without a running server |

**When you'd switch from Redis**: If running costs are a concern and persistence isn't needed → Python dict in development. If you need persistence without managing a Redis server → DynamoDB or managed Redis (Redis Cloud free tier).

---

## Section 2: FAISS — Long-Term Vector Memory

### Simple Explanation

*FAISS is like a smart filing cabinet that organises files not alphabetically or by date, but by meaning.*

A regular filing cabinet (SQL database) stores "CSV file tutorial" and "pandas read_csv guide" in completely separate places — they share no words. FAISS stores them near each other because they mean similar things.

When the Planner asks "find me anything about CSV processing", FAISS finds both even though neither contains the exact phrase "CSV processing".

### What is a Vector Embedding — Really Simply

Every piece of text gets converted into 1,536 numbers by OpenAI's `text-embedding-ada-002` model. This list of numbers is called a **vector** (just "list of numbers" in math language). Similar meanings produce similar numbers.

*Think of it like describing a movie: genre=sci-fi(0.9), romance=0.1, action=0.7, comedy=0.2. Two sci-fi action movies would have very similar numbers. FAISS finds movies with similar number profiles — not movies with similar titles.*

**Concrete example:**

```
Input text: "Sort a list of dictionaries by a key"
Output vector: [0.023, -0.051, 0.187, ..., 0.012]  ← 1,536 numbers

Input text: "Order items in a collection by a field name"
Output vector: [0.021, -0.049, 0.182, ..., 0.014]  ← very similar numbers!
```

A SQL database would find zero matches between these two phrases (no shared words). FAISS would rank them as highly similar because their vectors are close together in 1,536-dimensional space.

### What is FAISS and How Does It Search?

**Simple**: FAISS (Facebook AI Similarity Search) is software that stores millions of these number lists and finds the closest ones to a query extremely fast.

**Technical**: FAISS uses an Inverted File Index (IVF) or Hierarchical Navigable Small World (HNSW) graph structure to enable approximate nearest-neighbour search in high-dimensional vector spaces. For our use case (small index, `faiss-cpu`), it uses a flat L2 index which does exact nearest-neighbour search — slower than approximate methods but perfectly accurate for small-to-medium datasets.

The distance metric is **L2 (Euclidean distance)** — two vectors are similar if the straight-line distance between them in 1,536-dimensional space is small.

### What Gets Stored in FAISS

Every approved task solution gets stored after the Reviewer gives the APPROVED verdict:

```python
# In reviewer_agent.py, on APPROVED:
add_memory(
    text=f"Task: {task}\n\nSolution:\n{code}",
    metadata={
        "session_id": session_id,
        "task": task[:200],
        "verdict": "APPROVED",
        "timestamp": datetime.now(timezone.utc).isoformat()
    }
)
```

**What gets embedded** (converted to a vector): `"Task: Write a CSV reading function\n\nSolution:\nimport pandas as pd\n..."`

**What gets stored alongside the vector** (metadata): `{"session_id": "abc123", "task": "Write a CSV...", "verdict": "APPROVED", "timestamp": "2024-01-01T..."}`

When you search: `search_memory("CSV file processing", top_k=3)`:
1. "CSV file processing" is converted to a vector by OpenAI embeddings
2. FAISS finds the 3 stored vectors closest to it
3. Returns the original text + metadata + similarity score

### Why FAISS and Not a Regular Database

| Scenario | SQL Database | FAISS |
|---|---|---|
| Find task with exact title "Read CSV file" | ✅ Perfect | ✅ Works |
| Find tasks similar to "CSV processing" | ❌ No results | ✅ Finds related tasks |
| Find tasks about "file reading" when stored as "CSV parsing" | ❌ No match (different words) | ✅ Finds it (same meaning) |
| Store structured data like user accounts | ✅ Perfect | ❌ Wrong tool |
| Query speed on millions of records | ✅ Fast with indexes | ✅ Fast with ANN indexes |

*A regular database finds exact matches. FAISS finds conceptual matches. "Write a sort function" and "implement bubble sort" share zero words — SQL finds nothing. FAISS finds them as semantically related.*

### FAISS Index Persistence

The FAISS index is saved to disk at `FAISS_INDEX_PATH=./faiss_index`:
- **On startup**: `load_index()` in `api/main.py` lifespan loads the existing index
- **On every write**: `save_index()` is called after `add_memory()` — the index is persisted immediately
- **On shutdown**: `save_index()` is called again as a final safety save

**What happens if the server crashes mid-save?** The index file could be corrupt. The `load_index()` function wraps the load in a try/except — if loading fails, it starts with a fresh empty index. You lose previously stored memories but the system doesn't crash.

### Alternatives to FAISS

| Alternative | What It Is | Pros | Cons | When to Use |
|---|---|---|---|---|
| **FAISS** (current) | Local vector index file | Free, no network calls, works offline | Manual persistence management, single-process | Development, small datasets, privacy-sensitive deployments |
| **Chroma** | Local vector database with persistence | Easier API, automatic persistence, no manual save/load | Slightly slower than FAISS for large datasets | When FAISS's manual persistence is a pain point |
| **Pinecone** | Managed cloud vector database | Zero infrastructure, scales automatically, built-in backups | Costs money ($0.096/1M vectors/month), requires internet | Production with large datasets and team collaboration |
| **Weaviate** | Self-hosted vector database | Rich features (filtering, multi-tenancy), good APIs | Complex to set up and maintain | Large-scale production with advanced querying needs |
| **pgvector** | PostgreSQL extension | Vector search in your existing Postgres, SQL + vector | Slower than dedicated vector DBs at large scale | When you already use Postgres and want to avoid another service |

**When you'd switch**: Development → Chroma (easier setup). Scale to millions of vectors → Pinecone. Privacy/on-prem requirement → Weaviate.

---

## Section 3: FastAPI — The Gateway

### Simple Explanation

*FastAPI is the front door of the entire system. When you want to give the agents a task, you ring the doorbell (send an HTTP request). FastAPI opens the door, takes your request, hands it to the agents, and brings you back the result — all in the format you expect.*

Without FastAPI, you'd have no way to use the system except by running Python scripts manually. FastAPI turns the multi-agent pipeline into a proper service that any application or developer can call over the network.

### Why FastAPI Over Flask or Django?

| Feature | FastAPI | Flask | Django |
|---|---|---|---|
| **Speed** | Extremely fast (async-native) | Moderate (sync-first) | Moderate (sync-first) |
| **Async support** | First-class (built on Starlette) | Tacked on (messy) | Added in 3.1 (still awkward) |
| **Auto documentation** | Automatic (Swagger + ReDoc) | Manual (Flask-RESTX) | Manual (drf-spectacular) |
| **Type hints + validation** | Native (Pydantic models) | Manual | Django REST Framework serializers |
| **WebSocket support** | Native | Extension needed | Django Channels |
| **Learning curve** | Low | Very low | High |
| **Best for** | APIs + async + streaming | Simple scripts/APIs | Full web apps with templates |

We need async (agents are I/O-bound waiting for OpenAI), WebSocket (streaming), and auto-docs (developer experience) → FastAPI wins clearly.

### Every Endpoint — Explained Completely

---

#### POST /api/v1/task — Submit a Task

**What it does**: Accepts a task description, runs the full 4-agent pipeline, and returns the complete result when it finishes.

**Who calls it**: A frontend application, another microservice, or a developer testing via curl.

**Request:**
```bash
curl -X POST http://localhost:8000/api/v1/task \
  -H "Content-Type: application/json" \
  -d '{
    "task": "Write a Python function to sort a list of dictionaries by a key",
    "session_id": "optional-existing-session-id"
  }'
```

**Response:**
```json
{
  "session_id": "f4a2b8c1-3e5d-4f7a-9b0c-1d2e3f4a5b6c",
  "status": "approved",
  "final_output": "# Task Completed\n\n**Task:** Write a Python function...\n\n## Implementation\n```python\ndef sort_dicts(data, key):\n    return sorted(data, key=lambda x: x[key])\n```\n\n## Review\nVERDICT: APPROVED\nSUMMARY: Clean, concise implementation with correct behaviour.",
  "thought_trace": [
    {"agent": "planner", "thought": "Breaking task into 3 subtasks", "timestamp": "..."},
    {"agent": "researcher", "thought": "Researched 3 subtasks", "timestamp": "..."},
    {"agent": "coder", "thought": "Generated initial code. Running in sandbox.", "timestamp": "..."},
    {"agent": "reviewer", "thought": "Review verdict: APPROVED", "timestamp": "..."}
  ],
  "tool_calls": [
    {"tool": "web_search", "input": "sort list of dicts by key Python", "output": "5 results"},
    {"tool": "execute_code", "input": "attempt 1", "output": {"exit_code": 0}}
  ],
  "iterations": 1,
  "errors": []
}
```

**What happens internally**:
1. `session_id` is generated (UUID) if not provided
2. `run_pipeline(task, session_id)` is called — this runs in an executor thread (because LangGraph's sync graph would block the async event loop)
3. The result is saved to Redis with 24-hour TTL
4. `TaskResponse` Pydantic model validates and serialises the response

---

#### GET /api/v1/task/{session_id} — Retrieve Past Result

**What it does**: Returns the saved result for a previously run pipeline. Results are stored in Redis for 24 hours.

**Who calls it**: A user checking on a task they submitted earlier, or an async client that submitted via WebSocket and wants the full structured result.

**Request:**
```bash
curl http://localhost:8000/api/v1/task/f4a2b8c1-3e5d-4f7a-9b0c-1d2e3f4a5b6c
```

**Response**: Same format as POST `/api/v1/task` response above.

**If session not found (>24 hours or wrong ID):**
```json
{
  "detail": "No result found for session 'f4a2b8c1-...'. Sessions expire after 24 hours."
}
```
HTTP 404 status code.

---

#### WebSocket /api/v1/task/stream — Real-Time Streaming

**What it does**: Accepts a task over WebSocket, runs the pipeline, and streams each agent's thought as it happens in real-time.

**Why**: The pipeline takes 30–90 seconds. Without streaming, the user sees a blank screen for 90 seconds then suddenly gets the full result. With streaming, they see each agent's progress: "Planner is breaking the task..." → "Researcher is searching the web..." → "Coder is writing code..." → "Reviewer approved!"

**How to use (browser console):**
```javascript
const ws = new WebSocket("ws://localhost:8000/api/v1/task/stream");

ws.onopen = () => {
  ws.send(JSON.stringify({
    "task": "Build a REST API in FastAPI",
    "session_id": "optional-id"
  }));
};

ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  console.log(`[${msg.type}] ${msg.agent}: ${msg.content}`);
};
```

**Messages streamed (each is a JSON object):**

```json
{"type": "agent_update", "agent": "system", "content": "Pipeline started for session abc123", "timestamp": "..."}
{"type": "thought", "agent": "planner", "content": "Breaking task into 4 subtasks.", "timestamp": "..."}
{"type": "thought", "agent": "researcher", "content": "Researched 4 subtasks.", "timestamp": "..."}
{"type": "thought", "agent": "coder", "content": "Generated initial code. Running in sandbox.", "timestamp": "..."}
{"type": "thought", "agent": "reviewer", "content": "Review verdict: APPROVED", "timestamp": "..."}
{"type": "final", "agent": "system", "content": "# Task Completed\n...", "timestamp": "..."}
```

**Message types:**
| Type | When sent | Content |
|---|---|---|
| `agent_update` | When pipeline starts | Session ID confirmation |
| `thought` | After each agent completes | Agent's thought summary |
| `tool_call` | When a tool is invoked | Tool name and brief result |
| `final` | When pipeline completes | Full final output |
| `error` | On any error | Error description |

---

#### GET /api/v1/health — Health Check

**What it does**: Returns whether the system is healthy. Used by Docker's `HEALTHCHECK` and by monitoring systems.

**Request:**
```bash
curl http://localhost:8000/api/v1/health
```

**Response (healthy):**
```json
{
  "status": "ok",
  "redis_connected": true,
  "faiss_index_size": 42,
  "uptime_seconds": 3847.2
}
```

**Response (Redis down):**
```json
{
  "status": "ok",
  "redis_connected": false,
  "faiss_index_size": 42,
  "uptime_seconds": 3847.2
}
```

Note: status is still "ok" even if Redis is down — the system continues with in-memory fallback. This is a deliberate design choice: Redis failure is degraded operation, not total failure.

---

### WebSocket vs HTTP — Why We Need Both

**Simple**: A regular HTTP request is like sending a letter — you send it, wait, and eventually get one letter back. A WebSocket is like a phone call — both sides can send messages at any time, and the connection stays open.

**Technical**: HTTP is request-response: client sends one request, server sends one response, connection closes. WebSocket is full-duplex persistent connection: after the initial HTTP handshake (`Upgrade: websocket` header), the connection stays open and both client and server can send frames at any time with minimal overhead.

| Feature | REST (HTTP) | WebSocket |
|---|---|---|
| **Connection** | New connection per request | One persistent connection |
| **Direction** | Client → Server request, then Server → Client response | Both directions, any time |
| **Latency** | Higher (TCP handshake each time) | Lower after initial handshake |
| **Best for** | Discrete operations (submit task, get result) | Real-time updates, streaming |
| **Complexity** | Simpler | Slightly more complex |

**Alternatives to WebSocket:**
- **Server-Sent Events (SSE)**: Server can push messages, but client cannot send to server. Simpler than WebSocket but one-directional — fine for our streaming use case, but WebSocket is more future-proof.
- **Long polling**: Client asks "any updates?" every N seconds. Simple but wasteful — 29 out of 30 requests return nothing.
- **HTTP/2 Server Push**: Complex, limited browser support. Not practical.

We chose WebSocket because it supports bidirectional communication (future use: cancel a pipeline mid-execution), has native browser support, and FastAPI/Starlette support it natively.

---

## Section 4: Prometheus Monitoring

### Simple Explanation

*Prometheus is like a fitness tracker for the system — it constantly measures how fast things run, how many resources are used, and how often things fail.*

Without monitoring, you'd have no idea:
- Is the Coder Agent suddenly taking 3 minutes instead of 30 seconds? (model slowdown)
- Are we spending 10× more tokens than expected? (prompt inflation)
- Are correction loops increasing — meaning code quality is degrading?
- Is our WebSocket endpoint leaking connections?

Prometheus collects all these numbers automatically and stores them. Grafana visualises them as graphs.

### Every Metric Explained

---

#### `agent_latency_seconds` — How Long Each Agent Takes

**Type**: Histogram (tracks distribution of values, not just a single number)

**What it measures**: Time in seconds from when an agent starts to when it finishes

**Labels**: `{agent="planner"|"researcher"|"coder"|"reviewer"}`

**Why it matters**: If the Planner starts taking 45 seconds suddenly (was 2 seconds), that tells you:
- OpenAI is experiencing slowdowns
- The prompt is getting too long
- There's a bug causing retries

**Healthy value**: Planner ~1–3s, Researcher ~15–30s (web search + multiple LLM calls), Coder ~10–30s, Reviewer ~3–8s

**Alarm value**: Any agent > 120 seconds → likely hung/stuck

**Analogy**: *Like a stopwatch for each station on the assembly line — you know immediately if one station is backing up.*

---

#### `agent_tokens_used_total` — Token Budget Per Agent

**Type**: Counter (only goes up, tracks cumulative total)

**What it measures**: Total LLM tokens consumed by each agent across all pipeline runs

**Labels**: `{agent="planner"|"researcher"|"coder"|"reviewer"}`

**Why it matters**: OpenAI charges per token. If `agent_tokens_used_total{agent="researcher"}` is growing 3× faster than expected, your web search results might be too long, inflating the synthesis prompt.

**Healthy value**: Planner ~200–500 tokens/run, Researcher ~2000–5000 tokens/run (multiple subtasks × search results), Coder ~1000–3000 tokens/run, Reviewer ~500–1500 tokens/run

**Alarm value**: Any agent > 10,000 tokens/run → prompt is out of control

---

#### `pipeline_runs_total` — How Often Pipelines Run and Succeed

**Type**: Counter

**What it measures**: Total number of completed pipeline runs

**Labels**: `{status="approved"|"failed"|"max_iterations_reached"}`

**Why it matters**: `pipeline_runs_total{status="failed"}` / `pipeline_runs_total{status="approved"}` gives you your failure rate. If failures are climbing, something's broken.

**Healthy value**: >90% approved, <5% failed, <5% max_iterations_reached

---

#### `active_websocket_connections` — Live Connection Count

**Type**: Gauge (can go up AND down — unlike counters)

**What it measures**: Number of WebSocket connections currently open

**Why it matters**: A WebSocket connection that never closes is a memory leak. If this number grows forever and never decreases, you have a connection leak bug.

**Healthy value**: Fluctuates based on current users — should return to 0 when no tasks are running

**Alarm value**: Continuously increasing, never decreasing → connection leak

---

#### `self_correction_loops` — Code Quality Signal

**Type**: Histogram

**What it measures**: How many correction loops the Coder needed before producing passing code

**Labels**: `{agent="coder"}`

**Why it matters**: This is a leading indicator of code quality problems. If the average suddenly increases from 0.3 loops/run to 2.5 loops/run, something changed — maybe GPT-4o degraded, or a new type of task is harder to code, or the research quality dropped.

**Healthy value**: Average 0–1 loops per run (most code passes on first try)

**Alarm value**: Average > 2.5 loops/run consistently → code generation quality degraded

---

#### `memory_operations_total` — Memory Layer Health

**Type**: Counter

**What it measures**: Total reads and writes to Redis and FAISS

**Labels**: `{type="read"|"write", store="redis"|"faiss"}`

**Why it matters**: If Redis write rate drops to 0 but the system is still running, the fallback dict is being used — Redis might have gone down silently. If FAISS read rate is 0, the long-term memory is never being queried.

---

### Prometheus Architecture — How It Works

```
  ┌──────────────────┐
  │  FastAPI App     │
  │  (port 8001)     │
  │  /metrics        │◄──── Prometheus scrapes every 15s
  └──────────────────┘            │
                                  │
                         ┌────────▼────────┐
                         │   Prometheus    │
                         │   (port 9090)   │
                         │  Stores metrics │
                         │  time series    │
                         └────────┬────────┘
                                  │
                         ┌────────▼────────┐
                         │    Grafana      │
                         │   (port 3000)   │
                         │  Visualises as  │
                         │  dashboards     │
                         └─────────────────┘
```

*Prometheus works by pulling (scraping) metrics from your app rather than your app pushing to Prometheus. This is called the "pull model" — Prometheus decides when to check, not the app.*

**Why pull model?** If the app crashes, Prometheus will notice because scrapes stop arriving — you get an automatic alert. With push, a crashed app just stops pushing and you might not notice for a while.

### Alternatives to Prometheus

| Alternative | What It Is | Pros | Cons | When to Use |
|---|---|---|---|---|
| **Prometheus** (current) | Open-source, self-hosted metrics | Free, industry standard, Grafana native | Self-managed | Default choice for any tech stack |
| **Datadog** | SaaS monitoring platform | Easy setup, rich dashboards, APM included | Expensive ($15+/host/month) | Large teams that don't want to manage infrastructure |
| **CloudWatch** | AWS native monitoring | Integrated with all AWS services | AWS only, limited query language | AWS-first architectures |
| **Grafana Cloud** | Managed Prometheus | No self-hosting, free tier available | Eventual cost at scale | When you want Prometheus without managing it |
| **Custom logging** | Writing metrics to log files | Zero setup | No visualisation, no alerting, manual parsing | Never — use proper monitoring |

---

## Key Takeaways

- **Redis and FAISS solve different problems**: Redis for fast session lookups by exact key, FAISS for semantic similarity search across all history. You need both.
- **Vector embeddings convert meaning to numbers**: FAISS can find "pandas CSV" when you search "file reading in Python" because they have similar vectors — no shared keywords needed.
- **FastAPI's async design is non-negotiable** for this system: agents spend most of their time waiting for OpenAI — async lets other requests proceed during that wait.
- **WebSocket streaming turns a black box into glass**: Users see agent progress in real-time instead of waiting 60 seconds for a single response — dramatically better UX.
- **Prometheus metrics are your early warning system**: Rising correction loops, growing token counts, and stuck latencies all show up in metrics *before* users start complaining.
