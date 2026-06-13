# Stage 3 — LangGraph Pipeline

```
┌─────────────────────────────────────────────────────────────────────┐
│  WHAT'S IN THIS FILE                                                │
│                                                                     │
│  1. What LangGraph is — and why we chose it                         │
│  2. The AgentState object — every field explained                   │
│  3. The graph structure — every node and edge in detail             │
│  4. A complete walkthrough of one real task execution               │
│  5. LangGraph vs alternatives — comparison table                    │
│                                                                     │
│  READ TIME: ~25 minutes                                             │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Section 1: What is LangGraph — Really Simply

### Simple Version

*LangGraph is like a flowchart that comes alive.*

You've seen flowcharts before — boxes connected by arrows. You draw:
- Box 1: "Planner"
- Box 2: "Researcher"
- Arrow: Planner → Researcher

LangGraph lets you draw exactly that, but then it **executes it** — it runs each box (which is a Python function calling GPT-4o), passes data between them along the arrows, and handles the logic of "go back to box 3 if the result is not approved."

You don't write `if approved: go_to_end() else: go_back_to_coder()` scattered throughout your code. You declare the rules once at the graph level and LangGraph handles all the routing.

### Technical Version

LangGraph is a stateful graph execution framework built on top of LangChain. It models agent workflows as a directed graph where:
- **Nodes** are Python functions that take a state dict and return a modified state dict
- **Edges** are unconditional transitions between nodes
- **Conditional edges** are routing functions that decide which node to go to next based on the current state
- **State** is a shared TypedDict that persists across the entire graph execution

It uses a compilation step (`graph.compile()`) that validates the graph structure (no orphan nodes, no cycles without conditional exits) and returns an executable object.

### Why LangGraph Over Alternatives

| Framework | Simple Description | Strengths | Weaknesses | Best For |
|---|---|---|---|---|
| **LangGraph** | Flowchart-style graph | Precise control, native loops, stateful, great for complex pipelines | Steeper learning curve, requires understanding graph concepts | Complex multi-agent pipelines with conditional routing and loops |
| **CrewAI** | Role-based agent teams | Minimal code, human-readable setup, good defaults | Limited flow control, hard to implement custom loops | Simple 2–5 agent teams where you don't need custom routing |
| **AutoGen** | Agents talk to each other via messages | Natural conversation-based coordination | Unpredictable flow, hard to control precisely, non-deterministic | Research prototypes, chatty agents, open-ended exploration |
| **Plain Python** | Manual if/else function calls | Full control, no dependencies, easy to understand | You build all orchestration yourself, no built-in state management | Simple 2-agent systems or when LangGraph feels like overkill |

**We chose LangGraph because:**
1. The reviewer→coder loop requires a conditional edge — LangGraph handles this natively
2. We need a shared state object that all agents can read/write — LangGraph's TypedDict approach is clean
3. Graph compilation catches topology errors early (at startup, not at runtime)
4. It's the most widely adopted framework for complex agent pipelines as of 2024/2025

---

## Section 2: The State Object — What It Is and Why It Matters

### Simple Version

*The `AgentState` is like a shared Google Doc that all 4 agents can read and write to.*

When a task starts, a new AgentState document is created. Each agent opens it, reads what previous agents wrote, adds their own contribution, and closes it. The next agent picks it up from there.

Without this shared state, agents would have to email each other (pass individual messages), which quickly becomes messy. The shared document keeps everyone on the same page automatically.

### Every Field Explained

```python
class AgentState(TypedDict):
    task: str
    plan: list[str]
    research: str
    code: str
    review: str
    final_output: str
    iteration: int
    errors: list[str]
    thought_trace: list[dict]
    session_id: str
    tool_calls: list[dict]
    status: str
```

| Field | Type | Written By | Read By | What It Stores | What Breaks Without It |
|---|---|---|---|---|---|
| `task` | `str` | System (at start) | All agents | The original user request — never modified | Agents wouldn't know what problem they're solving |
| `plan` | `list[str]` | Planner | Researcher, Coder, Reviewer | Ordered list of subtasks | Researcher wouldn't know what to search; Coder wouldn't know what to build |
| `research` | `str` | Researcher | Coder | Markdown-formatted technical research per subtask | Coder would write code from GPT-4o's training data alone — potentially outdated or incorrect |
| `code` | `str` | Coder | Reviewer | The generated Python source code | Reviewer has nothing to review |
| `review` | `str` | Reviewer | Pipeline router, Coder (on retry) | Full review text with VERDICT and ISSUES | Pipeline wouldn't know whether to approve or loop back |
| `final_output` | `str` | Reviewer (on approval) | API response | Formatted final answer returned to the user | User would receive raw code with no context |
| `iteration` | `int` | Reviewer | Pipeline router | How many Coder→Reviewer cycles have completed | Without it, the pipeline could loop forever |
| `errors` | `list[str]` | Any agent | API response | Non-fatal errors from any stage | Silent failures — no way to know what went wrong |
| `thought_trace` | `list[dict]` | All agents | WebSocket stream, API response | Chronological log of every agent's thinking | No visibility into what agents did — system is a black box |
| `session_id` | `str` | System (at start) | All agents, memory layer | Unique UUID identifying this pipeline run | Redis and FAISS couldn't namespace data per session |
| `tool_calls` | `list[dict]` | Researcher, Coder | API response | Log of every external tool invocation | No audit trail of what tools were called |
| `status` | `str` | All agents | Health endpoint, WebSocket | Current pipeline stage | No way to know if pipeline is running, done, or failed |

### Why TypedDict?

**Simple**: A TypedDict is like a form with named fields. Python knows which fields exist and what type they should be, so it can warn you if you use the wrong field name.

**Technical**: TypedDict (from `typing_extensions`) provides structural subtyping at the type-checker level while remaining a plain dict at runtime. LangGraph's `StateGraph` requires a TypedDict so it can:
1. Validate that all nodes return the expected fields
2. Perform state merging (when parallel nodes write to the same state)
3. Provide autocomplete in IDEs

Using a regular `dict` would work at runtime but lose all type safety — a typo like `state["thougt_trace"]` would silently create a new key instead of raising an error.

---

## Section 3: The Graph Structure — Every Node and Edge

### Concepts First

**Node** *(simple)*: A station on an assembly line — it does one job and passes the product to the next station.

**Node** *(technical)*: A Python callable registered in the StateGraph. It receives the current AgentState, performs some work (typically an LLM call), mutates the state, and returns the updated state.

---

**Edge** *(simple)*: The conveyor belt between stations — it just moves the product forward automatically.

**Edge** *(technical)*: An unconditional transition `add_edge(from_node, to_node)` — when `from_node` finishes, execution always moves to `to_node` with no condition.

---

**Conditional Edge** *(simple)*: A fork in the road — "go left if approved, go right if needs revision." The road itself looks at the current state to decide which way to go.

**Conditional Edge** *(technical)*: `add_conditional_edges(from_node, routing_function, {return_value: next_node})` — the routing function receives the current state and returns a string that maps to a node name (or `END`).

---

### The Full Graph

```python
graph.add_node("planner", planner_node)
graph.add_node("researcher", researcher_node)
graph.add_node("coder", coder_node)
graph.add_node("reviewer", reviewer_node)

graph.add_edge(START, "planner")          # always: start → planner
graph.add_edge("planner", "researcher")   # always: planner → researcher
graph.add_edge("researcher", "coder")     # always: researcher → coder
graph.add_edge("coder", "reviewer")       # always: coder → reviewer

graph.add_conditional_edges(
    "reviewer",
    route_after_review,          # ← routing function
    {END: END, "coder": "coder"} # ← mapping: return value → next node
)
```

```
         START
           │
           ▼
    ┌─────────────┐
    │   PLANNER   │
    │    node     │
    └──────┬──────┘
           │  unconditional edge
           ▼
    ┌─────────────┐
    │  RESEARCHER │
    │    node     │
    └──────┬──────┘
           │  unconditional edge
           ▼
    ┌─────────────┐◄──────────────────────────────────────┐
    │    CODER    │                                       │
    │    node     │                                       │
    └──────┬──────┘                                       │
           │  unconditional edge                          │
           ▼                                              │
    ┌─────────────┐                                       │
    │  REVIEWER   │                                       │
    │    node     │                                       │
    └──────┬──────┘                                       │
           │                                              │
           │  conditional edge: route_after_review()      │
           │                                              │
    ┌──────┴──────────────────────────────────────────┐   │
    │                                                 │   │
    ▼                                                 ▼   │
  status == "approved"                         status == "needs_revision"
  OR iteration >= MAX_ITERATIONS               AND iteration < MAX_ITERATIONS
    │                                                 │   │
    ▼                                                 └───┘
   END                                          (loops back to coder)
```

### The Routing Function — Exactly How It Works

```python
def route_after_review(state: AgentState) -> str:
    settings = get_settings()

    if state["status"] == "approved":
        return END

    if state["iteration"] >= settings.max_iterations:
        # Force END — pipeline cannot loop forever
        state["final_output"] = f"Max iterations reached. Best code:\n{state['code']}"
        state["status"] = "max_iterations_reached"
        return END

    return "coder"  # maps to the "coder" node → loop back
```

*This function is the bouncer at the club. It checks your ID (the state), decides if you get in (continue to END) or get sent back (return to coder).*

Three possible outcomes:
1. `state["status"] == "approved"` → return `END` → pipeline finishes
2. `state["iteration"] >= MAX_ITERATIONS` → return `END` with a forced final output → prevent infinite loops
3. Neither → return `"coder"` → go back to the Coder for another attempt

---

## Section 4: Complete Execution Walkthrough

**Task**: `"Write a Python function to read a CSV file"`

### Step 1 — Initialisation (in `run_pipeline()`)

```python
state = AgentState(
    task="Write a Python function to read a CSV file",
    plan=[],
    research="",
    code="",
    review="",
    final_output="",
    iteration=0,
    errors=[],
    thought_trace=[],
    session_id="abc-123",
    tool_calls=[],
    status="pending"
)
```

State at this point: task filled in, everything else empty/zero.

### Step 2 — Planner Node Executes

LangGraph calls `planner_node(state)`:

1. Planner queries FAISS: `search_memory("Write a Python function to read a CSV file")` → returns empty (first run)
2. Planner calls GPT-4o with task + empty memory context
3. GPT-4o returns: `"1. Import pandas\n2. Define function with filepath parameter\n3. Use pd.read_csv()\n4. Handle FileNotFoundError\n5. Return DataFrame"`
4. `_parse_plan()` extracts the list
5. State updated:
   ```python
   state["plan"] = [
       "Import pandas",
       "Define function with filepath parameter",
       "Use pd.read_csv()",
       "Handle FileNotFoundError",
       "Return DataFrame"
   ]
   state["status"] = "planning_complete"
   state["thought_trace"] = [{"agent": "planner", "thought": "Breaking task into 5 subtasks", ...}]
   ```

LangGraph sees the unconditional edge `planner → researcher` → moves to Researcher.

### Step 3 — Researcher Node Executes

LangGraph calls `researcher_node(state)`:

1. Loops over `state["plan"]` — 5 subtasks
2. For each subtask, calls `web_search("Write a Python function to read a CSV file Import pandas", max_results=5)`
3. DuckDuckGo returns 5 results with titles, URLs, snippets
4. Calls GPT-4o: "Here are search results. Synthesise into a technical summary."
5. GPT-4o produces 1 paragraph per subtask
6. Saves combined research to Redis: `session:abc-123:research`
7. State updated:
   ```python
   state["research"] = """
   ### 1. Import pandas
   pandas is the standard library for CSV operations in Python.
   Install: pip install pandas. Import: import pandas as pd
   ...
   ### 3. Use pd.read_csv()
   pd.read_csv(filepath) returns a DataFrame. Key params: sep, header, dtype...
   """
   state["status"] = "research_complete"
   ```

LangGraph moves to Coder.

### Step 4 — Coder Node Executes

LangGraph calls `coder_node(state)`:

1. Builds prompt with task + plan + research
2. Calls GPT-4o → returns Python code
3. Strips markdown fences
4. Calls `execute_code.invoke({"code": generated_code})`
5. Subprocess runs the code:
   - Code imports pandas, defines function, no syntax errors
   - exit_code = 0 → SUCCESS on first try
6. State updated:
   ```python
   state["code"] = """
   import pandas as pd
   from pathlib import Path

   def read_csv_file(filepath: str) -> pd.DataFrame:
       path = Path(filepath)
       if not path.exists():
           raise FileNotFoundError(f"File not found: {filepath}")
       return pd.read_csv(path)
   """
   state["status"] = "coding_complete"
   ```

LangGraph moves to Reviewer.

### Step 5 — Reviewer Node Executes (First Time)

LangGraph calls `reviewer_node(state)`:

1. Builds review prompt with task + plan + code
2. Calls GPT-4o with `temperature=0.0`
3. GPT-4o responds:
   ```
   VERDICT: NEEDS_REVISION
   ISSUES:
   - Function does not return type annotation on return value
   - No docstring explaining parameters and return value
   SUMMARY: Minor documentation improvements needed.
   ```
4. `_parse_verdict()` extracts `"NEEDS_REVISION"`
5. State updated:
   ```python
   state["review"] = "VERDICT: NEEDS_REVISION\nISSUES:\n- ..."
   state["iteration"] = 1
   state["status"] = "needs_revision"
   ```

LangGraph calls `route_after_review(state)`:
- `state["status"] != "approved"`
- `state["iteration"] = 1 < MAX_ITERATIONS = 10`
- Returns `"coder"` → **routes back to Coder**

### Step 6 — Coder Node Executes Again (Iteration 2)

Now `state["review"]` has the specific issues. The Coder's prompt includes this feedback.

GPT-4o produces improved code with docstring and return type. Code runs. Goes to Reviewer again.

### Step 7 — Reviewer Node (Second Time) — APPROVED

```
VERDICT: APPROVED
SUMMARY: Code is clean, well-documented, handles edge cases correctly.
```

`route_after_review()` returns `END`.

### Step 8 — Reviewer Writes to FAISS

```python
add_memory(
    text="Task: Write a Python function to read a CSV file\n\nSolution:\nimport pandas as pd...",
    metadata={"session_id": "abc-123", "verdict": "APPROVED", "timestamp": "..."}
)
```

Next time someone asks about CSV reading, the Planner will find this.

### Final State Snapshot

```python
state = {
    "task": "Write a Python function to read a CSV file",
    "plan": ["Import pandas", "Define function", "Use pd.read_csv()", ...],
    "research": "### 1. Import pandas\n...",
    "code": "import pandas as pd\n...",
    "review": "VERDICT: APPROVED\n...",
    "final_output": "# Task Completed\n\n**Task:** ...\n## Implementation\n```python\n...",
    "iteration": 2,
    "errors": [],
    "thought_trace": [
        {"agent": "planner", "thought": "Breaking into 5 steps", ...},
        {"agent": "researcher", "thought": "Researched 5 subtasks", ...},
        {"agent": "coder", "thought": "Generated initial code. Running in sandbox.", ...},
        {"agent": "reviewer", "thought": "Review verdict: NEEDS_REVISION", ...},
        {"agent": "coder", "thought": "Coding complete. Corrections made: 0.", ...},
        {"agent": "reviewer", "thought": "Review verdict: APPROVED", ...}
    ],
    "session_id": "abc-123",
    "tool_calls": [{"tool": "web_search", ...}, {"tool": "execute_code", ...}],
    "status": "approved"
}
```

---

## Section 5: Why LangGraph Over Alternatives — Detailed

### The Core Question: Why Not Just Write Python if/else?

Here is what the pipeline would look like without LangGraph:

```python
# Without LangGraph — manual orchestration
async def run_pipeline(task):
    state = init_state(task)

    state = run_planner(state)
    state = await run_researcher(state)

    for iteration in range(MAX_ITERATIONS):
        state = run_coder(state)
        state = run_reviewer(state)

        if state["status"] == "approved":
            break

    return state
```

This works for 4 agents. But:
- Adding parallel agent execution requires `asyncio.gather()` with manual state merging
- Adding checkpointing (saving progress mid-pipeline so it can be resumed) requires building your own persistence layer
- Debugging which node caused a failure requires manual logging
- Adding new routing rules (e.g., "if errors > 5, skip Coder and go to Reviewer") means editing multiple places

LangGraph handles all of this as first-class features.

### Why Not CrewAI?

CrewAI is great for simpler pipelines:
```python
# CrewAI approach
crew = Crew(
    agents=[planner, researcher, coder, reviewer],
    tasks=[plan_task, research_task, code_task, review_task],
    process=Process.sequential
)
crew.kickoff(inputs={"task": user_task})
```

This is beautifully simple — but CrewAI doesn't natively support:
- Looping back from reviewer to coder based on state
- Fine-grained control over the routing condition
- Inspecting state at each step for streaming

### Why Not AutoGen?

AutoGen models agents as conversational participants who send messages to each other. This works naturally for "two agents debating the best solution" but is hard to control for "Coder must retry exactly N times if Reviewer rejects."

AutoGen pipelines are harder to make deterministic and harder to trace — which matters for production systems where you need to explain why a specific output was produced.

---

## Key Takeaways

- **LangGraph is a flowchart that runs as code** — you declare nodes (agents) and edges (connections) and it handles execution, state passing, and routing.
- **The AgentState TypedDict is the backbone** — it's the single shared data structure that connects all agents. Every field serves a specific purpose.
- **Conditional edges are what enable self-correction** — without them, you'd need manual if/else loops in Python, which become unmanageable as complexity grows.
- **The routing function is the pipeline's decision logic** — two rules: approve → END, revise AND within limit → loop, revise AND at limit → force END.
- **LangGraph wins over alternatives on complex pipelines** with loops, shared state, and the need for deterministic routing — CrewAI wins for simplicity, AutoGen wins for conversational agents.
