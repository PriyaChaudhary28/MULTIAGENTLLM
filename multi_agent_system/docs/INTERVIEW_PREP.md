# Interview Prep — Multi-Agent LLM Orchestration System

```
┌─────────────────────────────────────────────────────────────────────┐
│  WHAT'S IN THIS FILE                                                │
│                                                                     │
│  42 interview questions across 8 categories, each with:            │
│  - What to say first (1-2 lines, immediate confident answer)        │
│  - What to add for depth (technical follow-up)                      │
│  - Buzzwords to drop (keywords interviewers want to hear)           │
│                                                                     │
│  + Quick Revision Sheet at the end (42 one-liners)                 │
│                                                                     │
│  READ TIME: 30 min full read, 10 min quick revision sheet          │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Category 1 — Project Overview

---

**Q1: Walk me through this project end to end.**

> **Say first:** "I built a multi-agent LLM orchestration system where 4 specialised AI agents — Planner, Researcher, Coder, and Reviewer — work as a pipeline to solve complex software engineering tasks. The user submits a task via a FastAPI REST or WebSocket endpoint, LangGraph routes it through the pipeline, the code is executed in a sandbox and self-corrected up to 3 times, and the final approved result is returned with a full thought trace."
>
> **Add if they want depth:** "The infrastructure stack is Python/FastAPI/LangGraph on the application layer, Redis for short-term session memory with TTL-based expiry, FAISS for long-term vector memory using OpenAI text embeddings for semantic search, DuckDuckGo for live web search (no API key), and Prometheus/Grafana for observability. Everything runs in Docker Compose with credentials isolated in a single `credentials.env` file."
>
> **Buzzwords to drop:** multi-agent orchestration, LangGraph StateGraph, self-correction loop, vector memory, Prometheus metrics, async FastAPI, WebSocket streaming

---

**Q2: Why multi-agent instead of a single GPT-4o call?**

> **Say first:** "A single GPT-4o call for complex tasks suffers from role confusion, context degradation, and no self-correction. Specialised agents each get a focused system prompt for their one job — which consistently outperforms a generalist 'do everything' prompt by 20–30% on complex multi-step tasks."
>
> **Add if they want depth:** "The key gains are: 1) Specialisation — each agent's system prompt is tuned for its specific task (planning vs. coding vs. reviewing), so GPT-4o performs better. 2) Self-correction — the Coder actually runs its code in a subprocess and feeds the error back to GPT-4o for fixing — single calls can't do this. 3) Memory — FAISS long-term memory means the system improves with each session. 4) Observability — every agent logs its thought trace, which is streamed via WebSocket and stored for audit."
>
> **Buzzwords to drop:** specialisation, system prompt engineering, self-correction loop, context window management, emergent capability

---

**Q3: How did you achieve the improvement in task completion quality?**

> **Say first:** "The improvement comes from four compounding factors: specialised system prompts, the execute-then-self-correct loop, research grounding via live web search, and cross-session FAISS memory. Each alone gives a moderate improvement; together they compound."
>
> **Add if they want depth:** "Specialised prompts prevent the quality degradation that happens when one model is asked to plan, research, code, and review simultaneously. The self-correction loop catches runtime errors before the Reviewer even sees the code — the Coder runs the code in a subprocess, reads the actual Python traceback, and fixes it. Research grounding means the Coder writes against current library APIs, not training data that may be 1–2 years out of date. FAISS memory means the Planner starts with context from similar past tasks."
>
> **Buzzwords to drop:** multi-step pipeline, grounding, retrieval-augmented generation (RAG), hallucination reduction, self-critique loop

---

**Q4: What was the hardest part of building this?**

> **Say first:** "The hardest part was the LangGraph conditional routing — making the reviewer→coder loop work correctly with state mutation while preventing infinite cycles. Getting the state transitions right between APPROVED/NEEDS_REVISION verdicts, iteration counting, and the MAX_ITERATIONS safety cap took several iterations."
>
> **Add if they want depth:** "The second hardest was the async/sync boundary: LangGraph's StateGraph compiles to a synchronous callable, but FastAPI is async. Running a sync LangGraph graph from an async endpoint without blocking the event loop required `loop.run_in_executor(None, graph.invoke, state)` — putting the sync graph call in a thread pool executor. Getting the WebSocket streaming to work alongside this (streaming thought trace entries while the pipeline runs in a thread) was non-trivial."
>
> **Buzzwords to drop:** conditional edges, state machine, async/sync boundary, event loop, thread pool executor, race conditions

---

**Q5: How would you explain this project to a non-technical person?**

> **Say first:** "I built a team of 4 AI specialists who work together to solve complex programming problems. The first AI breaks the problem into steps. The second researches how to solve each step. The third writes the code. The fourth checks if the code is good — and if not, sends it back to the third to fix. The whole process is automatic."
>
> **Add if they want depth:** "Think of it like a software development team compressed into a pipeline: project manager, researcher, developer, and code reviewer — except each 'person' is GPT-4o with a specialised set of instructions. The pipeline runs in about 30–90 seconds and produces working, reviewed code."
>
> **Buzzwords to drop:** pipeline, specialisation, automation, quality gate

---

## Category 2 — LangGraph & Agent Design

---

**Q6: What is LangGraph and why did you use it over CrewAI or AutoGen?**

> **Say first:** "LangGraph is a stateful graph execution framework from LangChain that lets you model agent workflows as directed graphs with conditional routing. I chose it because I needed precise control over the reviewer→coder loop — specifically, the ability to loop back conditionally with a counter to prevent infinite cycles. CrewAI doesn't support this natively and AutoGen's conversation-based model makes deterministic flow control difficult."
>
> **Add if they want depth:** "LangGraph's key advantage here is the `add_conditional_edges()` method: you define a routing function that inspects the current state and returns the next node name. This is exactly what we need — after Reviewer runs, check `state['status']` and `state['iteration']`: if 'approved' or at max iterations, return END; otherwise return 'coder'. CrewAI would require custom hacks to implement this. AutoGen would model it as a conversation between agents which is harder to make deterministic."
>
> **Buzzwords to drop:** stateful graph, conditional edges, deterministic routing, StateGraph, compiled graph, LangChain ecosystem

---

**Q7: What is a StateGraph and how does it work?**

> **Say first:** "A StateGraph is LangGraph's core data structure — you register nodes (Python functions that process the shared state), add edges (transitions between nodes), and compile the graph into an executable object. When you invoke the graph, it executes nodes in the order defined by the edges, passing the shared state between them."
>
> **Add if they want depth:** "Technically: `StateGraph(AgentState)` creates a graph typed to our `AgentState` TypedDict. Each node is a function `(state: AgentState) -> AgentState` — it receives the full state, mutates it, and returns it. `add_edge(A, B)` means after A completes, always go to B. `add_conditional_edges(A, fn, {val: node})` means after A, call `fn(state)` and go to whichever node its return value maps to. `graph.compile()` validates the graph structure and returns an `CompiledGraph` object with an `invoke()` method."
>
> **Buzzwords to drop:** TypedDict, node registration, edge routing, compiled graph, state mutation, directed acyclic graph (with conditional cycles)

---

**Q8: Explain the self-correction loop — how does it work technically?**

> **Say first:** "The Coder generates code, runs it in a subprocess, and checks the exit code. If exit code is non-zero, it sends the original broken code plus the exact Python traceback to GPT-4o with a 'fix this' prompt. The fixed code is run again. This repeats up to SELF_CORRECTION_LOOPS times (default 3)."
>
> **Add if they want depth:** "The key technical detail is that we pass the actual error output — not a vague 'it failed'. GPT-4o can read a Python traceback like `TypeError: unsupported operand type(s) for +: 'int' and 'str' at line 15` and understand exactly what went wrong. The subprocess execution uses `subprocess.Popen` with `shell=False` (never `shell=True` — that's a command injection vulnerability), a 30-second timeout via `proc.communicate(timeout=30)`, and a safety pre-check that blocks dangerous patterns like `os.system`, `eval()`, and `exec()` before any code ever runs."
>
> **Buzzwords to drop:** exit code, subprocess isolation, shell=False, command injection prevention, trampoline pattern, LLM self-critique

---

**Q9: What is a conditional edge in LangGraph?**

> **Say first:** "A conditional edge is a fork in the execution graph — instead of always going to the same next node, it calls a routing function that inspects the current state and returns which node to go to next."
>
> **Add if they want depth:** "In code: `graph.add_conditional_edges('reviewer', route_after_review, {END: END, 'coder': 'coder'})`. The `route_after_review` function receives the current AgentState, checks `state['status']` and `state['iteration']`, and returns either `END` (string literal from langgraph) or `'coder'` (node name). LangGraph maps the return value to the actual next node using the dict passed as the third argument. Without conditional edges, you'd need to implement all routing logic manually in each node, which is fragile and hard to reason about at scale."
>
> **Buzzwords to drop:** routing function, conditional edge, END sentinel, state inspection, deterministic routing, graph topology

---

**Q10: How do you prevent infinite loops in the reviewer-coder cycle?**

> **Say first:** "Two layers of protection: first, the `iteration` counter in AgentState is incremented by the Reviewer on every cycle. Second, the routing function checks `state['iteration'] >= MAX_ITERATIONS` and forces END if the limit is reached, writing the best available code to `final_output`."
>
> **Add if they want depth:** "The MAX_ITERATIONS config (default 10) is loaded from `credentials.env` via the Settings class. If reached: the routing function patches `state['final_output']` with a 'max iterations reached' message containing the best code produced, sets `state['status'] = 'max_iterations_reached'`, and returns END. The Prometheus `pipeline_runs_total{status='max_iterations_reached'}` counter tracks how often this safety valve triggers — a rising count indicates code generation quality issues worth investigating."
>
> **Buzzwords to drop:** circuit breaker, safety valve, MAX_ITERATIONS, counter-based termination, Prometheus alerting

---

**Q11: What does the AgentState contain and why is it a TypedDict?**

> **Say first:** "AgentState is the shared data structure that flows through every node in the LangGraph graph. It contains 12 fields covering the task, plan, research, code, review, final output, iteration counter, errors, thought trace, session ID, tool calls, and status. It's a TypedDict because LangGraph requires TypedDict for type-safe state management — it validates that all nodes return the expected fields."
>
> **Add if they want depth:** "TypedDict (from `typing_extensions`) provides structural type checking at the mypy/IDE level while remaining a plain dict at runtime — so there's zero performance overhead. LangGraph's StateGraph takes the TypedDict class as its type parameter (`StateGraph(AgentState)`) and uses it to validate node signatures. The key design decision: every agent only writes its own specific fields (Planner writes `plan`, Researcher writes `research`, etc.) — this prevents accidental state corruption where one agent overwrites another's work."
>
> **Buzzwords to drop:** TypedDict, structural typing, mypy, state schema, LangGraph type parameter, field ownership

---

**Q12: How would you add a 5th agent to this pipeline?**

> **Say first:** "Add a new node function, register it with `graph.add_node()`, and insert it into the edge chain. For example, a Documenter agent after Reviewer's approval: `add_edge('reviewer', 'documenter')` and update the conditional edge to only go to END from the Documenter."
>
> **Add if they want depth:** "The concrete steps: 1) Create `agents/documenter_agent.py` with a `run_documenter(state: AgentState) -> AgentState` function. 2) Add `documenter` field to AgentState TypedDict. 3) In `pipeline.py`: `graph.add_node('documenter', documenter_node)`. 4) Remove direct `END` return from reviewer's approval path; instead add `graph.add_edge('reviewer', 'documenter')` on approval (which requires splitting the conditional edge). 5) Add `graph.add_edge('documenter', END)`. The beauty of LangGraph: the rest of the system is unchanged."
>
> **Buzzwords to drop:** graph extensibility, node registration, edge rewiring, separation of concerns, open/closed principle

---

**Q13: What happens if the Planner agent crashes mid-execution?**

> **Say first:** "The exception is caught in `run_planner()`, an error is appended to `state['errors']`, and a single-step fallback plan is written containing just the original task. The pipeline continues — Researcher receives the degraded plan, Coder works with it, and the system produces a lower-quality but non-crashing result."
>
> **Add if they want depth:** "The try/except in `run_planner()` catches any exception from the LLM call and falls back to `state['plan'] = [task]` — a one-step plan that just says 'do the whole task'. This is a graceful degradation pattern: instead of crashing the entire pipeline, we produce a degraded result and record the failure in `state['errors']`. The error is visible in the API response and in Prometheus metrics (`pipeline_runs_total{status='failed'}` won't increment because the pipeline did complete — it produced output, just with a degraded plan)."
>
> **Buzzwords to drop:** graceful degradation, circuit breaker, fallback strategy, error propagation, defensive programming

---

## Category 3 — Memory Architecture

---

**Q14: Why two memory systems — Redis AND FAISS?**

> **Say first:** "They solve fundamentally different problems. Redis is for fast session-scoped lookups by exact key — 'give me the research from session abc123'. FAISS is for semantic similarity search across all history — 'find me anything similar to CSV file processing, regardless of the exact words used'. You can't do one's job with the other."
>
> **Add if they want depth:** "Redis operates in sub-millisecond time, stores JSON, and uses key-based lookup — perfect for the Researcher storing its output so the Coder can retrieve it. FAISS stores 1,536-dimensional float vectors (OpenAI embeddings) and uses approximate nearest-neighbour search — perfect for the Planner asking 'have we solved a similar task before?'. Using only Redis would lose semantic search. Using only FAISS would lose TTL-based cleanup and fast key-value storage."
>
> **Buzzwords to drop:** working memory vs long-term memory, semantic search, vector similarity, TTL, key-value vs vector store

---

**Q15: What is a vector embedding and how does FAISS use it?**

> **Say first:** "A vector embedding is a list of 1,536 numbers (floats) that represents the meaning of a piece of text. OpenAI's `text-embedding-ada-002` model converts text to these vectors such that semantically similar texts produce numerically similar vectors. FAISS stores these vectors and finds the ones closest to a query vector using L2 distance."
>
> **Add if they want depth:** "When you call `add_memory('Task: sort a list')`: 1) The text is sent to OpenAI Embeddings API which returns a [float] × 1536. 2) FAISS adds this vector to its index with an integer ID. 3) Metadata (session_id, timestamp, etc.) is stored separately, mapped by ID. When you call `search_memory('ordering a collection')`: 1) The query is embedded to a vector. 2) FAISS performs L2 nearest-neighbour search — finds the K stored vectors with smallest Euclidean distance. 3) Returns the original texts + metadata + similarity scores."
>
> **Buzzwords to drop:** embedding model, high-dimensional space, L2 distance, nearest-neighbour search, semantic similarity, cosine distance

---

**Q16: What is TTL and why did you set it to 1 hour for Redis?**

> **Say first:** "TTL (Time To Live) is an automatic expiry time on a Redis key. After 3600 seconds (1 hour), Redis deletes the key automatically. We set research to 1 hour because research results are tied to a specific session and become stale — if a session goes inactive for more than an hour, any retry would re-research anyway."
>
> **Add if they want depth:** "Two different TTLs in our system: research keys get 3600 seconds (1 hour) — short because research is session-specific and quickly stale. Result keys get 86400 seconds (24 hours) — longer because users might want to retrieve their result later in the day. Without TTL, Redis would accumulate every session ever run until it runs out of RAM, requiring manual cleanup. Redis's `SETEX` command atomically sets value + TTL in one command, which is important for correctness."
>
> **Buzzwords to drop:** TTL, SETEX, automatic expiry, memory management, cache invalidation, LRU eviction

---

**Q17: How does FAISS find similar memories — what algorithm does it use?**

> **Say first:** "Our FAISS deployment uses an exact flat index (IndexFlatL2) which does brute-force L2 distance comparison across all stored vectors. For small datasets (thousands of vectors), this is fast enough. At scale, FAISS supports approximate nearest-neighbour algorithms like HNSW or IVF which trade a small accuracy loss for massive speed gains."
>
> **Add if they want depth:** "L2 distance (Euclidean distance) is the straight-line distance between two points in 1,536-dimensional space. Two vectors are 'similar' if this distance is small. `similarity_search_with_score(query, k=5)` returns the K vectors with the smallest L2 distance to the query vector. The LangChain FAISS wrapper abstracts the index type — you can change from IndexFlatL2 to IndexIVFFlat (much faster at scale) by configuring the FAISS factory string, without changing any application code."
>
> **Buzzwords to drop:** IndexFlatL2, L2 distance, approximate nearest-neighbour, HNSW, IVF, dimensionality, brute-force search

---

**Q18: What happens to FAISS data if the server restarts?**

> **Say first:** "The FAISS index is saved to disk at `FAISS_INDEX_PATH` after every `add_memory()` call, so it survives restarts. On startup, `load_index()` in the FastAPI lifespan loads the saved index. If loading fails (corrupt file), it starts fresh with an empty index."
>
> **Add if they want depth:** "The persistence lifecycle: startup → `FAISS.load_local(path, embeddings)` → catches exception if corrupt → falls back to `_vector_store = None` (fresh index created on first write). Shutdown → `save_index()` called in lifespan cleanup. Every write → `save_local()` called immediately after adding vectors. The risk is a crash between write and save — we mitigate this by saving after every single write (not batching). A more robust solution would be Chroma or Pinecone which handle durability internally."
>
> **Buzzwords to drop:** persistence, FAISS.save_local, lifespan hooks, crash recovery, graceful degradation, write-through persistence

---

**Q19: When would you replace FAISS with Pinecone?**

> **Say first:** "I'd replace FAISS with Pinecone when: the dataset grows beyond ~100K vectors (FAISS gets slow without ANN indexes), when multiple server instances need to share the same vector store (FAISS is single-process), or when managed infrastructure is preferable to self-managed index files."
>
> **Add if they want depth:** "The migration is straightforward — LangChain's FAISS and Pinecone vectorstores share the same interface (`add_texts`, `similarity_search_with_score`). The code change is swapping `FAISS.from_texts()` for `Pinecone.from_texts()` and adding the Pinecone API key to `credentials.env`. The main tradeoffs: Pinecone costs ~$0.096/1M vectors/month but provides managed scaling, automatic backups, and multi-tenant support. For a production system with millions of stored task solutions and multiple server replicas, Pinecone is clearly better. For solo development or small teams, FAISS is free and sufficient."
>
> **Buzzwords to drop:** ANN (Approximate Nearest Neighbour), horizontal scaling, managed service, LangChain abstraction layer, multi-tenancy

---

## Category 4 — API & Streaming

---

**Q20: Why FastAPI over Flask or Django?**

> **Say first:** "FastAPI is async-native, which is essential here — agents spend most of their time waiting for OpenAI API responses (I/O-bound work). With async, FastAPI can serve other requests while waiting for OpenAI, rather than blocking. Flask and Django are synchronous-first, making async awkward. FastAPI also provides automatic Swagger docs and native WebSocket support."
>
> **Add if they want depth:** "FastAPI is built on Starlette (ASGI) and Pydantic. ASGI (Asynchronous Server Gateway Interface) vs WSGI (Flask/Django's default): ASGI supports async/await natively and WebSockets. The performance difference: under I/O-bound load, FastAPI handles 10–50× more concurrent requests than Flask because async never blocks a thread — it yields control during awaits. Pydantic models (TaskRequest, TaskResponse) provide automatic request validation and response serialisation with zero boilerplate."
>
> **Buzzwords to drop:** ASGI, async/await, I/O-bound, non-blocking, Pydantic validation, OpenAPI spec, Starlette

---

**Q21: What is a WebSocket and why did you use it instead of regular HTTP?**

> **Say first:** "A WebSocket is a persistent bidirectional connection between client and server that starts as an HTTP request and upgrades to a two-way communication channel. We use it because the pipeline takes 30–90 seconds — WebSocket lets us stream each agent's progress in real-time so the user sees what's happening instead of waiting for a single delayed response."
>
> **Add if they want depth:** "The WebSocket handshake: client sends HTTP GET with `Upgrade: websocket` header. Server responds with HTTP 101 Switching Protocols. After that, both sides communicate via WebSocket frames with minimal overhead (2-14 byte frame headers vs. full HTTP headers on every message). In FastAPI: `@router.websocket('/path')` with `async def endpoint(websocket: WebSocket)`. The connection stays open through the entire pipeline run, allowing us to push every thought trace entry as it's generated."
>
> **Buzzwords to drop:** protocol upgrade, full-duplex, HTTP 101, frame-based communication, real-time streaming, SSE vs WebSocket

---

**Q22: How does streaming work in your system — technically?**

> **Say first:** "The WebSocket endpoint calls `stream_pipeline()` which is an async generator. It first yields a 'started' message, then runs the full pipeline in an asyncio Task, awaits its completion, and finally iterates over `final_state['thought_trace']`, yielding each entry as a JSON-serialisable StreamMessage."
>
> **Add if they want depth:** "The current implementation buffers — the pipeline runs to completion, then streams all thought trace entries. True per-token streaming would require making each agent return an async generator and piping tokens directly to the WebSocket. The current approach is simpler and still useful: thought trace entries appear rapidly after pipeline completion, giving the user a full replay of the pipeline's reasoning. Upgrading to true streaming requires switching from `llm.invoke()` to `llm.astream()` in each agent, which is a medium effort refactor."
>
> **Buzzwords to drop:** async generator, asyncio Task, thought trace, replay streaming vs real-time streaming, astream, WebSocket frame

---

**Q23: What is the difference between REST and WebSocket?**

> **Say first:** "REST is request-response: client sends one request, server sends one response, connection closes. WebSocket is persistent: after the initial handshake, both sides can send messages at any time without re-establishing a connection."
>
> **Add if they want depth:** "REST is stateless by design — each request contains all necessary information, and the server doesn't maintain connection state. WebSocket is stateful — the server must track the open connection (memory per connection). This is why we use `active_websockets` Gauge in Prometheus — a growing number of connections that never decreases indicates a connection leak. REST is better for discrete operations (submit task, get result). WebSocket is better for real-time updates, live dashboards, and anything where the server needs to push data to the client unprompted."
>
> **Buzzwords to drop:** stateless vs stateful, request-response vs event-driven, connection state, HTTP/1.1 vs WebSocket protocol, server push

---

**Q24: How would you add authentication to this API?**

> **Say first:** "I'd add JWT (JSON Web Token) authentication using FastAPI's dependency injection. A `/auth/token` endpoint would accept credentials and return a signed JWT. Every other endpoint would declare a `Depends(get_current_user)` dependency that validates the token."
>
> **Add if they want depth:** "Concrete implementation using `python-jose` and `passlib`: create a `POST /auth/token` endpoint that validates username/password against a database, generates a JWT signed with the `API_SECRET_KEY` from `credentials.env` with a 30-minute expiry. Create `get_current_user` as a FastAPI dependency that extracts the Bearer token from the `Authorization` header, decodes it, and returns the user object. Add `current_user: User = Depends(get_current_user)` to any protected endpoint. For WebSocket authentication: pass the token as a query parameter (`ws://host/stream?token=...`) since WebSocket headers aren't as accessible in browsers."
>
> **Buzzwords to drop:** JWT, Bearer token, FastAPI dependencies, OAUTH2, python-jose, passlib, stateless authentication

---

## Category 5 — Monitoring & Observability

---

**Q25: What Prometheus metrics did you implement and why those specifically?**

> **Say first:** "Six metrics covering the four things that matter most in an LLM system: latency (how slow?), cost (how expensive?), reliability (how often does it fail?), and resource leaks (any connections stuck open?). Specifically: agent_latency_seconds (Histogram per agent), agent_tokens_used_total (Counter per agent), pipeline_runs_total (Counter by status), active_websocket_connections (Gauge), self_correction_loops (Histogram), and memory_operations_total (Counter by type and store)."
>
> **Add if they want depth:** "Each metric was chosen to answer a specific operational question: agent_latency catches model slowdowns before users notice. agent_tokens catches prompt inflation that burns OpenAI budget. pipeline_runs tracks success/failure rates. active_websockets detects connection leaks. self_correction_loops is a leading indicator of code quality degradation. memory_operations detects if Redis/FAISS are being used correctly (if Redis write count drops to zero, the fallback dict is silently running)."
>
> **Buzzwords to drop:** SLI (Service Level Indicator), observability, leading indicator, counter vs histogram vs gauge, cardinality, Prometheus scrape

---

**Q26: What is a Histogram vs Counter vs Gauge in Prometheus?**

> **Say first:** "Counter: only goes up (total requests, total tokens). Gauge: goes up AND down (current connections, current queue size). Histogram: tracks distribution of values (how many requests took 0-1s? 1-5s? 5-30s?) — also auto-calculates sum and count for averages."
>
> **Add if they want depth:** "Counter: atomic increment only, never resets except on process restart. Good for: cumulative totals. Gauge: can be set to any value. Good for: current state snapshots. Histogram: buckets pre-defined values (in our case: 0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0 seconds). Each `observe(value)` call increments the appropriate bucket counter plus the sum and count. From this you can compute percentiles in Grafana with `histogram_quantile(0.95, rate(agent_latency_seconds_bucket[5m]))` — the p95 latency. Summary is like Histogram but calculates quantiles client-side (more accurate but no aggregation across instances)."
>
> **Buzzwords to drop:** counter monotonicity, gauge state, histogram buckets, quantile calculation, rate(), histogram_quantile, cardinality

---

**Q27: How would you set up an alert if agent latency exceeds 30 seconds?**

> **Say first:** "In Prometheus alerting rules (prometheus.yml), define an alert that fires when `agent_latency_seconds` P95 exceeds 30 seconds for 5 consecutive minutes. Route the alert to a notification channel (PagerDuty, Slack, email) via Alertmanager."
>
> **Add if they want depth:** "Prometheus alert rule YAML:
```yaml
groups:
  - name: agent_alerts
    rules:
      - alert: AgentHighLatency
        expr: histogram_quantile(0.95, rate(agent_latency_seconds_bucket[5m])) > 30
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: 'Agent {{ $labels.agent }} P95 latency > 30s'
```
The `for: 5m` prevents false alerts from transient spikes — the condition must hold for 5 minutes before firing. Route via Alertmanager to Slack with a webhook."
>
> **Buzzwords to drop:** Prometheus alerting rules, Alertmanager, P95 latency, `for` clause, alert routing, SLO (Service Level Objective)

---

**Q28: What does observability mean and why does it matter?**

> **Say first:** "Observability means being able to understand the internal state of a system by looking at its external outputs — metrics, logs, and traces. It matters because you can't fix what you can't see. Without observability, when something goes wrong at 2am, you're guessing."
>
> **Add if they want depth:** "The three pillars: Metrics (Prometheus) — aggregated numbers over time (how many requests, average latency). Logs — individual events in text form (what happened, when, with what data). Traces — end-to-end request tracking across services (which path did request X take through which components?). Our system covers metrics well (Prometheus) and has structured logging (`logging.info/warning/error`). The thought_trace in AgentState is a form of distributed tracing — it records every decision each agent made. A production enhancement would be OpenTelemetry integration for proper distributed tracing."
>
> **Buzzwords to drop:** three pillars (metrics, logs, traces), OpenTelemetry, distributed tracing, MTTD (Mean Time To Detect), cardinality, structured logging

---

## Category 6 — Tools & Design Decisions

---

**Q29: Why DuckDuckGo for web search instead of Google Search API?**

> **Say first:** "DuckDuckGo requires zero API key or credit card — it works immediately with no setup, no account, no cost. This aligned with the project's goal of requiring only an OpenAI key to run. Google Search API costs $5/1,000 queries and requires Google Cloud setup."
>
> **Add if they want depth:** "The `duckduckgo-search` library uses DuckDuckGo's unofficial API which has no rate limit guarantees and occasionally breaks when DuckDuckGo updates their site. For a production system, I'd replace it with Tavily (purpose-built for AI agents, free tier of 1,000 searches/month, returns richer content including full page text) or SerpAPI (supports Google results). The tradeoff is developer friction (another API key, another billing account) vs reliability. For this project, zero-friction setup was the priority."
>
> **Buzzwords to drop:** zero-dependency setup, unofficial API risks, Tavily, SerpAPI, rate limiting, grounding

---

**Q30: How does the code executor sandbox work and what are its limitations?**

> **Say first:** "The sandbox has two layers: a static analysis check that blocks dangerous patterns (os.system, eval, exec, subprocess, socket, etc.) before any code runs, and a subprocess execution with `shell=False` and a 30-second timeout. The limitations are that it's not true isolation — a clever piece of code could still access the filesystem or environment variables."
>
> **Add if they want depth:** "The safety check in `_is_code_safe()` scans the code string for ~15 dangerous patterns and also attempts `ast.parse()` to catch syntax errors before execution. The subprocess runs with `subprocess.Popen([sys.executable, '-c', code], shell=False)`. `shell=False` prevents shell injection — `shell=True` would allow `;rm -rf /` appended to the command. The 30-second timeout uses `proc.communicate(timeout=30)` which sends SIGKILL to the process tree after expiry and drains the pipes to prevent deadlock. True sandboxing would require Docker-in-Docker (container-level isolation), gVisor (syscall-level isolation), or a managed service like E2B."
>
> **Buzzwords to drop:** static analysis, AST parsing, shell injection, SIGKILL, process isolation, Docker-in-Docker, gVisor, E2B

---

**Q31: Why did you use GPT-4o for all agents — wouldn't cheaper models work?**

> **Say first:** "GPT-4o for all agents was the simplest starting point — one model, consistent behaviour, maximum quality. In production, I'd tier the models: GPT-3.5-turbo for Planner (simple decomposition), GPT-4-turbo for Researcher (synthesis), GPT-4o only for Coder and Reviewer where quality matters most. This would cut costs by 60–80%."
>
> **Add if they want depth:** "The cost breakdown per run at GPT-4o prices (~$7,900 total tokens × $0.005/1K ≈ $0.04/run) vs tiered ($0.008/run) — significant at scale. The quality risk of using cheaper models: the Planner's task is structured output (numbered list) which GPT-3.5-turbo handles well. The Researcher is synthesis which GPT-4-turbo handles well. The Coder generates complex code — quality degrades noticeably with GPT-3.5. The Reviewer makes security assessments — GPT-4o is worth the cost here. The design is already ready for tiering: each agent instantiates its own `ChatOpenAI()` instance, so adding a per-agent model config variable is straightforward."
>
> **Buzzwords to drop:** model tiering, cost optimisation, quality/cost tradeoff, per-agent configuration, prompt engineering

---

**Q32: Why Docker for this project?**

> **Say first:** "Docker ensures the system runs identically on any machine — no 'it works on my laptop' problems. It also manages the service dependencies (Redis, Prometheus, Grafana) automatically — one `docker-compose up` starts everything instead of requiring separate manual installations."
>
> **Add if they want depth:** "Five specific reasons: 1) Reproducibility — `python:3.11-slim` base image guarantees consistent Python version and OS. 2) Dependency isolation — requirements are installed in the container, not polluting the host system. 3) Service orchestration — `docker-compose.yml` declares all 4 services (app, redis, prometheus, grafana) and their dependencies, health checks, and volumes in one file. 4) Security — the app runs as non-root user `appuser` inside the container. 5) Environment variables — all services load `credentials.env` via `env_file`, ensuring consistent config across services."
>
> **Buzzwords to drop:** reproducibility, containerisation, dependency isolation, docker-compose orchestration, non-root user, health checks, volume persistence

---

**Q33: What is CORS and why did you enable it in FastAPI?**

> **Say first:** "CORS (Cross-Origin Resource Sharing) is a browser security mechanism that blocks JavaScript on one domain from making requests to an API on a different domain. We enable it with `allow_origins=['*']` so any frontend (React app on localhost:3000, etc.) can call our API on localhost:8000 during development."
>
> **Add if they want depth:** "By default, browsers block fetch() requests from `http://localhost:3000` to `http://localhost:8000` because the ports differ — this is the 'same-origin policy'. The CORS middleware adds `Access-Control-Allow-Origin: *` to responses, telling the browser it's allowed. In production, `allow_origins=['*']` should be replaced with `allow_origins=['https://yourdomain.com']` — wildcard is a security risk in production because it allows any website to make authenticated requests to your API. FastAPI's CORSMiddleware handles preflight OPTIONS requests automatically."
>
> **Buzzwords to drop:** same-origin policy, preflight request, Access-Control-Allow-Origin, CORS headers, XSS, wildcard origin risk

---

## Category 7 — Scaling & Production

---

**Q34: How would you scale this to handle 1000 concurrent tasks?**

> **Say first:** "The current architecture handles ~10 concurrent tasks via FastAPI's async. For 1,000, I'd add a Celery task queue with Redis as the broker: the HTTP endpoint enqueues the task and returns immediately with a task_id, and a pool of Celery workers (separate processes, potentially on separate machines) process tasks from the queue."
>
> **Add if they want depth:** "The full scaling stack: Celery workers behind a Redis queue for task distribution. Kubernetes Deployments for auto-scaling workers based on queue depth. Pinecone replacing FAISS (FAISS is single-process). Redis Cluster for high-availability session storage. A CDN or caching layer for repeated/identical task requests. OpenAI rate limit management via an exponential backoff library (tenacity). At 1,000 concurrent tasks × ~7,900 tokens each, you'd exhaust a standard OpenAI tier quickly — you'd need to apply for higher rate limits or implement per-user token budgets."
>
> **Buzzwords to drop:** Celery, task queue, worker pool, horizontal scaling, Kubernetes, Redis Cluster, rate limit management, exponential backoff

---

**Q35: What breaks first when this system gets more traffic?**

> **Say first:** "OpenAI API rate limits break first. Each pipeline run makes 8–15 LLM calls totaling ~7,900 tokens. At 10 concurrent runs, that's ~79,000 tokens/minute — near the default rate limit for many OpenAI tiers."
>
> **Add if they want depth:** "Second to break: FAISS — it's a single-process in-memory index. Multiple server instances can't share one FAISS index file safely (concurrent writes → file corruption). Third: the Redis connection pool under high concurrent access. Fourth: the code executor — unlimited concurrent subprocess executions could saturate CPU. Fifth: FastAPI itself — but this is the hardest to saturate since it's async. The fix order: 1) Implement tenacity retry with exponential backoff for OpenAI calls. 2) Move FAISS to Pinecone. 3) Add Redis connection pooling. 4) Limit code executor parallelism with a Semaphore."
>
> **Buzzwords to drop:** rate limiting, FAISS single-process limitation, connection pooling, semaphore, bottleneck analysis, capacity planning

---

**Q36: How would you add a human approval step between Coder and Reviewer?**

> **Say first:** "Use LangGraph's interrupt mechanism: add a 'human_approval' node between coder and reviewer that saves the state to a persistent checkpoint, sends a WebSocket notification to the user, and pauses execution. A new API endpoint `POST /api/v1/task/{session_id}/approve` resumes the graph from the checkpoint."
>
> **Add if they want depth:** "LangGraph supports `interrupt_before=['reviewer']` in `graph.compile()` — the graph pauses before entering the reviewer node, saves state to a checkpointer (e.g., `RedisSaver(redis_client)`). The checkpoint stores the full AgentState serialised to Redis. The resume endpoint calls `graph.invoke(None, config={'configurable': {'thread_id': session_id}})` to resume from where it left off. The WebSocket connection would need to stay open or reconnect to receive the final result."
>
> **Buzzwords to drop:** human-in-the-loop, LangGraph checkpointing, RedisSaver, interrupt_before, state persistence, async workflow

---

**Q37: What would you change if you had to run this without OpenAI (fully local)?**

> **Say first:** "Replace `ChatOpenAI` with `ChatOllama` (via LangChain's Ollama integration) pointing to a local Llama 3 70B or Mistral instance. Replace `OpenAIEmbeddings` with `OllamaEmbeddings` or `HuggingFaceEmbeddings` for FAISS. Everything else stays the same."
>
> **Add if they want depth:** "The LangChain abstraction layer makes this straightforward — both `ChatOpenAI` and `ChatOllama` implement the same `BaseChatModel` interface, so the agent code doesn't need to change. Install Ollama, pull `llama3:70b`, set `OPENAI_API_KEY=` empty and add `OLLAMA_BASE_URL=http://localhost:11434`. For embeddings, `nomic-embed-text` via Ollama produces 768-dimensional vectors (update `FAISS_DIMENSION=768` in credentials.env). Quality will be lower than GPT-4o — especially for the Coder and Reviewer where GPT-4o's advantage is most pronounced."
>
> **Buzzwords to drop:** Ollama, local LLM, LangChain abstraction, model portability, HuggingFace embeddings, embedding dimensions, privacy-preserving AI

---

**Q38: How do you handle OpenAI API rate limits?**

> **Say first:** "Currently, errors from OpenAI are caught in the agents' try/except blocks and recorded in `state['errors']` — a graceful degradation but no retry. For production, I'd add the `tenacity` library for exponential backoff retries on rate limit errors."
>
> **Add if they want depth:** "With tenacity:
```python
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from openai import RateLimitError

@retry(
    retry=retry_if_exception_type(RateLimitError),
    wait=wait_exponential(multiplier=1, min=4, max=60),
    stop=stop_after_attempt(5)
)
def call_llm(messages):
    return llm.invoke(messages)
```
This retries up to 5 times with exponential backoff (4s, 8s, 16s, 32s, 60s). For request-level rate limits (RPM), this works well. For token-level limits (TPM), the fix is reducing prompt size — primarily by limiting research summary length and code history passed to correction prompts."
>
> **Buzzwords to drop:** exponential backoff, tenacity, RateLimitError, retry strategy, jitter, RPM vs TPM rate limits

---

## Category 8 — Behavioral

---

**Q39: What would you improve if you had 2 more weeks?**

> **Say first:** "Two priorities: security and streaming. Security: replace the subprocess code executor with a proper sandbox (E2B or Docker-in-Docker). Streaming: switch each agent from `llm.invoke()` to `llm.astream()` so users see tokens appearing in real-time, not all-at-once after agent completion."
>
> **Add if they want depth:** "Third priority: model tiering — use GPT-3.5-turbo for the Planner (cuts cost by 90% on that agent with no quality loss), GPT-4-turbo for the Researcher, and GPT-4o only for Coder and Reviewer. Fourth: Chroma replacing FAISS for more robust persistence. Fifth: a proper test coverage increase — currently at ~60%, would push to 90%+ and add integration tests that mock the LangGraph graph execution end-to-end."
>
> **Buzzwords to drop:** security hardening, token streaming, model tiering, integration testing, test coverage, cost optimisation

---

**Q40: What did you learn about multi-agent systems from building this?**

> **Say first:** "The biggest insight: the quality of the system is bounded by the quality of the inter-agent interfaces — specifically, what format each agent produces and how the next agent consumes it. Getting Planner output into a format Researcher can reliably loop over, and Reviewer output into a format the pipeline router can deterministically parse, was where I spent most of my debugging time."
>
> **Add if they want depth:** "Second insight: temperature matters more than I expected. Setting Reviewer to `temperature=0.0` (deterministic) vs 0.1 made a huge difference in reliability — at 0.1, occasionally the Reviewer would produce malformed output that `_parse_verdict()` couldn't handle. Third: self-correction only works because we pass the actual error — not a summary. GPT-4o given `TypeError: unsupported operand type(s) for +: 'int' and 'str'` fixes it instantly. Given 'the code had an error' it often makes it worse."
>
> **Buzzwords to drop:** interface contracts, determinism, structured output, prompt engineering, feedback quality, emergent behaviour

---

**Q41: How is this different from just chaining prompts in a Python script?**

> **Say first:** "A chain of prompts in a Python script is brittle — error handling, state management, retry logic, and routing are all manual and get messy fast. LangGraph provides a declarative graph where routing rules, state schema, and error handling are defined once and apply consistently. More importantly, a prompt chain can't loop — the reviewer→coder loop is fundamentally a graph cycle, not a linear chain."
>
> **Add if they want depth:** "Concrete differences: 1) State management: a Python script passes variables between function calls; LangGraph uses a typed shared state dict with validation. 2) Conditional routing: a Python script uses if/else scattered through code; LangGraph uses conditional edges declared at the graph level. 3) Observability: a Python script has no built-in thought trace or streaming; LangGraph's state passes naturally through every node. 4) Cycles: Python functions can't easily call themselves or loop back to previous functions without manual implementation — LangGraph graph cycles are first-class. 5) Checkpointing: LangGraph can save and resume graph state mid-execution; a Python script cannot."
>
> **Buzzwords to drop:** declarative vs imperative, state machine, graph cycles, checkpointing, observability, separation of concerns

---

**Q42: Why is multi-agent AI a hard problem?**

> **Say first:** "Three fundamental challenges: coordination (how do agents share state and avoid conflicts?), communication (what format do agents use to pass information, and how does format mismatch degrade quality?), and emergence (agent interactions produce unexpected behaviours that weren't programmed explicitly — sometimes good, often bad)."
>
> **Add if they want depth:** "The coordination problem is why we chose a shared state model (AgentState TypedDict) over message-passing between agents — message-passing introduces serialisation/deserialisation errors and ambiguous formats. The communication problem manifests as 'garbage in, garbage out' — if the Planner produces a poorly formatted plan, every downstream agent degrades. This is why we spent significant effort on output parsing (`_parse_plan`, `_parse_verdict`). The emergence problem is hardest — LLMs are non-deterministic, so an agent that works well alone may behave unexpectedly when another agent's output becomes its input. The self-correction loop is a partial mitigation: it catches many emergent failures at the code execution layer."
>
> **Buzzwords to drop:** coordination, communication protocols, emergent behaviour, non-determinism, structured outputs, inter-agent interfaces, multi-agent debugging

---

## Quick Revision Sheet

*Read this 10 minutes before your interview. One-line answers to all 42 questions.*

| # | Question (Short) | One-Line Answer |
|---|---|---|
| 1 | Walk through project | 4 specialised GPT-4o agents (Plan→Research→Code→Review) in LangGraph pipeline with Redis+FAISS memory and FastAPI WebSocket streaming |
| 2 | Why multi-agent? | Specialised prompts + self-correction loop + memory = 20–30% better quality than single GPT-4o call |
| 3 | How did quality improve? | Specialisation + execute-then-self-correct + live web research grounding + cross-session FAISS memory |
| 4 | Hardest part? | LangGraph conditional routing for reviewer→coder loop + async/sync boundary with run_in_executor |
| 5 | Explain to non-tech | 4 AI specialists (PM, Researcher, Dev, QA) work as an automated pipeline — 30-90 seconds, produces working reviewed code |
| 6 | Why LangGraph? | Native conditional edges for review loops; CrewAI can't loop back, AutoGen can't be made deterministic |
| 7 | What is StateGraph? | Directed graph of Python functions sharing a TypedDict state; nodes process state, edges define execution order |
| 8 | Self-correction loop? | Generate code → run in subprocess → if exit_code!=0 → send code+traceback to GPT-4o → fix → repeat up to 3 times |
| 9 | Conditional edge? | Routing function that inspects state and returns next node name; `route_after_review()` returns END or "coder" |
| 10 | Prevent infinite loops? | `iteration` counter + `MAX_ITERATIONS` check in routing function forces END and writes best available output |
| 11 | Why TypedDict? | LangGraph requires it; provides type safety at IDE level, plain dict at runtime, validates node return signatures |
| 12 | Add 5th agent? | add_node(), add_edge() in pipeline.py, add field to AgentState, no other code changes needed |
| 13 | Planner crashes? | try/except writes fallback plan `[task]`, records error in state["errors"], pipeline continues with degraded plan |
| 14 | Why Redis AND FAISS? | Redis: fast exact-key session lookups with TTL. FAISS: semantic similarity search across all history. Different jobs. |
| 15 | What is a vector embedding? | Text → list of 1,536 floats representing meaning. Similar meanings → similar numbers. FAISS finds closest vectors. |
| 16 | Why 1-hour TTL? | Research is session-specific and stale after 1 hour; prevents unbounded Redis memory growth |
| 17 | FAISS algorithm? | IndexFlatL2 — brute-force L2 distance (Euclidean) in 1,536-dimensional space. Exact, fast for small datasets. |
| 18 | FAISS on restart? | save_local() called after every write + on shutdown. load_local() on startup. Corrupt file → fresh empty index. |
| 19 | When to use Pinecone? | >100K vectors, multiple server instances sharing index, or when managed persistence beats free DIY FAISS |
| 20 | Why FastAPI? | Async-native (agents are I/O-bound), native WebSocket, Pydantic validation, auto Swagger docs |
| 21 | Why WebSocket? | Pipeline takes 30-90s; WebSocket streams agent progress in real-time vs waiting for single delayed response |
| 22 | How streaming works? | stream_pipeline() async generator yields thought trace entries after pipeline completes; each sent as JSON frame |
| 23 | REST vs WebSocket? | REST: request-response, stateless, connection closes. WebSocket: persistent, bidirectional, server can push anytime. |
| 24 | Add authentication? | JWT Bearer tokens via FastAPI Depends(); python-jose for token signing; API_SECRET_KEY in credentials.env |
| 25 | Which metrics and why? | Latency (slowdowns), tokens (cost), pipeline runs (success rate), websockets (leak detection), corrections (quality signal), memory ops (layer health) |
| 26 | Histogram vs Counter vs Gauge? | Counter: only up (totals). Gauge: up and down (current state). Histogram: distribution of values (percentiles). |
| 27 | Alert on 30s latency? | Prometheus rule: histogram_quantile(0.95, ...) > 30 for 5m → Alertmanager → Slack |
| 28 | What is observability? | Ability to understand system state from external outputs: metrics (Prometheus) + logs + traces (thought_trace) |
| 29 | Why DuckDuckGo? | Zero setup, no API key, no cost. Replace with Tavily for production reliability. |
| 30 | Code sandbox? | Pattern blocking (15 dangerous imports) + subprocess(shell=False) + 30s timeout. Not true isolation — use E2B for production. |
| 31 | Why GPT-4o everywhere? | Simplest starting point, max quality. Production: tier to GPT-3.5 for Planner, GPT-4o only for Coder/Reviewer — saves 70% cost. |
| 32 | Why Docker? | Reproducibility, service orchestration (Redis+Prometheus+Grafana in one compose file), non-root security, volume persistence |
| 33 | What is CORS? | Browser security blocks cross-origin JS requests. `allow_origins=["*"]` permits any domain. Restrict to specific domains in production. |
| 34 | Scale to 1000 tasks? | Celery task queue + Redis broker + worker pool + Kubernetes + Pinecone (replaces FAISS) |
| 35 | What breaks first? | OpenAI rate limits. Then: FAISS multi-process conflicts. Then: Redis connections. Then: CPU from code executor. |
| 36 | Add human approval? | LangGraph interrupt_before + RedisSaver checkpointing + new `/approve` endpoint to resume graph execution |
| 37 | Run without OpenAI? | ChatOllama (Llama 3 70B) replaces ChatOpenAI. OllamaEmbeddings replaces OpenAIEmbeddings. Same LangChain interface. |
| 38 | Handle rate limits? | tenacity library: @retry with exponential backoff on RateLimitError, max 5 attempts, waits 4→8→16→32→60s |
| 39 | 2 more weeks improvements? | E2B sandbox (security), token streaming via astream() (UX), model tiering (cost), Chroma (persistence) |
| 40 | What did you learn? | System quality is bounded by inter-agent interface quality. Temperature matters. Self-correction only works with actual error messages. |
| 41 | Different from prompt chaining? | Graph cycles, shared typed state, declarative routing, built-in checkpointing — things a script can't do cleanly |
| 42 | Why is multi-agent hard? | Coordination (shared state), communication (format mismatch degrades quality), emergence (unexpected agent interactions) |
