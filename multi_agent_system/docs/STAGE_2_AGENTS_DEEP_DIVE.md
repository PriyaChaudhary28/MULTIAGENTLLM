# Stage 2 — Agents Deep Dive

```
┌─────────────────────────────────────────────────────────────────────┐
│  WHAT'S IN THIS FILE                                                │
│                                                                     │
│  Deep dive into all 4 agents:                                       │
│  1. Planner Agent  — the project manager                            │
│  2. Researcher Agent — the technical analyst                        │
│  3. Coder Agent — the engineer (with self-correction loop)          │
│  4. Reviewer Agent — the QA gatekeeper                              │
│                                                                     │
│  For each agent: what it does, why, system prompt explained,        │
│  tools used, example input/output, GPT-4o justification             │
│                                                                     │
│  READ TIME: ~35 minutes                                             │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Agent 1: Planner Agent

### Simple Explanation

The Planner reads your task and breaks it into a numbered to-do list — like a project manager who hears "we need a new website" and immediately writes: "1. Design wireframes, 2. Set up server, 3. Build frontend, 4. Write tests, 5. Deploy."

Without this step, the other agents would start writing code before understanding what needs to be built, or research things that aren't relevant.

### What the Planner Does — Step by Step

1. **Receives the user's raw task** from the shared AgentState — this is the original, unstructured text the user typed

2. **Queries FAISS long-term memory** — searches for similar tasks solved before. If someone asked "sort a list of dicts" two weeks ago, that context is retrieved and fed into the planning prompt. This prevents the planner from reinventing the wheel.

3. **Builds the prompt** — combines the task text with any retrieved memory context into a message for GPT-4o

4. **Calls GPT-4o** with a specialised system prompt that instructs it to *only* plan — not to research, not to code, just decompose

5. **Parses the response** — extracts the numbered list from GPT-4o's output. The `_parse_plan()` function handles cases where GPT formats the list differently (1. vs 1) vs • etc.)

6. **Records the thought trace** — appends an entry to `state["thought_trace"]` with the plan, latency, and token count. This is what gets streamed to the client over WebSocket.

7. **Records Prometheus metrics** — logs how long it took and how many tokens were used, so we can monitor performance over time

8. **Writes the plan to AgentState** — `state["plan"] = [...]` so the Researcher can pick it up next

### The System Prompt — Explained Line by Line

```python
SYSTEM_PROMPT = """You are a planning agent specialised in software engineering tasks.
Given a user task, decompose it into a clear, ordered list of concrete subtasks.

Rules:
- Output ONLY a numbered list, one subtask per line.
- Each subtask must be specific, actionable, and independently completable.
- Do not include explanations outside the list.
- Maximum 10 subtasks.

Example output:
1. Define the data model and schema
2. Implement CRUD operations
3. Add input validation
4. Write unit tests
5. Document the API
"""
```

| Line | What it tells GPT-4o | Why it matters |
|---|---|---|
| `"You are a planning agent specialised in software engineering tasks"` | Sets the role — GPT-4o performs significantly better when given a specific identity | Without role-setting, GPT-4o acts as a general assistant and produces vague plans |
| `"decompose it into a clear, ordered list of concrete subtasks"` | Defines the exact output format | Without this, GPT-4o might write paragraphs of explanation instead of a list |
| `"Output ONLY a numbered list"` | Prevents GPT-4o from adding preamble like "Sure! Here is your plan:" | Preamble breaks the parser that extracts the numbered lines |
| `"Each subtask must be specific, actionable"` | Forces concrete steps like "Use pandas.read_csv()" instead of vague ones like "read the file" | Vague subtasks lead to vague research and vague code |
| `"independently completable"` | Each step should make sense on its own | Enables parallel execution in future versions |
| `"Maximum 10 subtasks"` | Prevents over-planning | More than 10 steps makes the downstream agents' prompts too long and expensive |
| The example output | Shows GPT-4o the exact format expected — this is called "few-shot prompting" | GPT-4o learns format from examples much better than from descriptions alone |

### Tools This Agent Uses

| Tool | What it does | Analogy | If it fails | Alternative |
|---|---|---|---|---|
| `ChatOpenAI` (GPT-4o) | Generates the decomposed plan | The brain doing the thinking | Falls back to a 1-step plan with the original task | Could use Claude 3.5, GPT-4-turbo — quality similar |
| `search_memory()` (FAISS) | Finds similar past tasks | Checking your notes before starting a new project | Returns empty list — planning continues without past context; no crash | Could skip and always plan fresh — cheaper but misses reuse opportunities |

### Example Input → Output

**Input (from `AgentState.task`):**
```
Write a Python script that reads a CSV file, computes the average of each numeric column,
and saves the results to a new CSV file.
```

**Output (written to `AgentState.plan`):**
```python
[
  "Parse and validate the input CSV file path",
  "Read the CSV file using pandas.read_csv()",
  "Identify all numeric columns using select_dtypes()",
  "Compute column-wise mean values",
  "Format results as a new DataFrame",
  "Save results to output CSV using DataFrame.to_csv()",
  "Add error handling for missing file and invalid data"
]
```

**Why this format**: A Python list of strings is the cleanest format to pass to the Researcher — it can loop over each item and search for each one separately.

### Why GPT-4o Specifically?

- **Simple**: It's the best model currently available at following complex multi-step instructions accurately and consistently
- **Technical**: GPT-4o has strong instruction-following capabilities, low hallucination rate on structured tasks, and its context window handles the combined task+memory context reliably

| Alternative | Cost | Quality | When to use it |
|---|---|---|---|
| **GPT-4o** (current) | ~$0.005/1K tokens | Best | Default choice for complex planning |
| **GPT-4-turbo** | ~$0.001/1K tokens | 90% as good | If cost is a concern and plans don't need to be perfect |
| **Claude 3.5 Sonnet** | ~$0.003/1K tokens | Very similar | If you want a second opinion or alternative style |
| **Llama 3 70B** (local) | Free | ~80% as good | If privacy is critical and OpenAI is not an option |
| **GPT-3.5-turbo** | ~$0.0005/1K tokens | Much lower | Only for simple tasks — degrades significantly on complex planning |

---

## Agent 2: Researcher Agent

### Simple Explanation

The Researcher takes the plan and, for each step in it, searches the web and asks GPT-4o to summarise what it found. It's like having a smart research assistant who reads 5 web pages about each topic and gives you a one-paragraph summary of the most useful information.

The output goes straight to the Coder — so the Coder doesn't have to know anything about the latest library APIs or best practices from memory. It reads them from the research.

### What the Researcher Does — Step by Step

1. **Reads `state["plan"]`** — gets the list of subtasks from the Planner

2. **For each subtask**, runs a web search via DuckDuckGo with the query: `"<original task> <subtask>"`. Combining the original task with the subtask narrows the search to relevant results.

3. **Calls `format_search_results()`** — converts the raw search results (list of dicts with title/url/snippet) into a human-readable block of text

4. **Calls GPT-4o** with the search results + a synthesis prompt — asks it to distil the key technical information into a concise summary

5. **Accumulates summaries** — one per subtask, numbered to match the plan

6. **Saves to Redis** — `await save_context(session_id, "research", combined_research, ttl=3600)` — the research is available for 1 hour in case the Coder needs to retry

7. **Writes to AgentState** — `state["research"] = combined_research`

8. **Records metrics** — total tokens used across all subtask calls, total latency

### The System Prompt — Explained Line by Line

```python
SYSTEM_PROMPT = """You are a research agent.
You will receive a software engineering subtask and web search results relevant to it.
Synthesise the information into a concise, factual technical summary.

Rules:
- Be specific and technical.
- Include relevant code patterns, best practices, or library APIs when found.
- Cite sources by URL when relevant.
- Keep each subtask summary under 300 words.
"""
```

| Line | What it tells GPT-4o | Why it matters |
|---|---|---|
| `"You are a research agent"` | Focuses GPT-4o on synthesis, not generation | GPT-4o won't try to write code — that's not its job here |
| `"Synthesise the information"` | Combines multiple sources into one summary | Without this, GPT-4o might just repeat the first search result verbatim |
| `"Be specific and technical"` | Produces output useful for a coder, not a layman | "Use `pd.read_csv(filepath, dtype=str)` to preserve leading zeros" is useful; "read the file" is not |
| `"Include code patterns, best practices, or library APIs"` | Extracts the most actionable content from web results | This is the data the Coder will use to write better code |
| `"Cite sources by URL"` | Adds traceability | If the Coder has questions, they can follow the URL |
| `"Keep each summary under 300 words"` | Prevents the research document from getting too long | A 10-subtask research doc at 300 words each = 3,000 words — already substantial for a prompt |

### Tools This Agent Uses

| Tool | What it does | Analogy | If it fails | Alternative |
|---|---|---|---|---|
| `web_search` (DuckDuckGo) | Fetches current web results for each subtask | A researcher going to the library | Returns empty list; summary is generated from GPT-4o's training data alone — may be outdated | Tavily API (more reliable, more results, paid), Google Search API (paid), Bing API (paid) |
| `ChatOpenAI` (GPT-4o) | Synthesises search results into a technical summary | An analyst reading the research and writing the executive summary | Error recorded in `state["errors"]`; that subtask summary reads "Research unavailable" | Same alternatives as Planner — Claude, Llama 3 |
| `save_context` (Redis) | Persists research to Redis with 1-hour TTL | Saving notes to the desk for use during this work session | Falls back to in-memory dict — no crash | Could skip Redis and pass research directly through state — Redis adds resilience if agent restarts |

### Example Input → Output

**Input:**
- `state["task"]`: `"Write a script that reads a CSV and computes column averages"`
- `state["plan"][1]`: `"Read the CSV file using pandas.read_csv()"`

**Web search query sent**: `"Write a script that reads a CSV and computes column averages Read the CSV file using pandas.read_csv()"`

**Output section in `state["research"]`:**
```markdown
### 2. Read the CSV file using pandas.read_csv()

pandas.read_csv() is the standard function for reading CSV files in Python.
Key parameters:
- `filepath_or_buffer`: path string or URL
- `dtype`: specify column types explicitly to avoid inference errors
- `na_values`: list of strings to treat as NaN
- `encoding`: default 'utf-8', use 'latin-1' for legacy files

Best practice: always wrap in a try/except to handle FileNotFoundError.

Example:
```python
import pandas as pd
try:
    df = pd.read_csv('data.csv')
except FileNotFoundError:
    raise ValueError(f"CSV file not found")
```

Source: https://pandas.pydata.org/docs/reference/api/pandas.read_csv.html
```

---

## Agent 3: Coder Agent

### Simple Explanation

The Coder takes the plan and the research, and writes Python code to implement the whole thing. Then it actually runs the code in a safe sandbox to check if it works. If the code crashes, it reads the error message, fixes the code, and tries again — up to 3 times. This is the self-correction loop.

*Like a chef who tastes their dish, adjusts the seasoning, tastes again — and repeats until it's right, up to 3 times, before serving.*

### What the Coder Does — Step by Step

1. **Reads `state["plan"]`** and **`state["research"]`** from AgentState

2. **Builds the initial coding prompt** — combines task + plan + research into a structured prompt for GPT-4o

3. **Calls GPT-4o** to generate the code (with `temperature=0.1` — low randomness for consistent, deterministic code)

4. **Strips markdown fences** — GPT-4o sometimes wraps code in ` ```python ``` ` — the `_extract_code()` function removes these so we get pure Python

5. **Runs the code** via `execute_code.invoke()` — the sandboxed subprocess executor. Gets back: `{stdout, stderr, exit_code, timed_out, blocked}`

6. **Checks exit_code**:
   - `exit_code == 0` → success → done
   - `exit_code != 0` → failure → enter self-correction loop
   - `blocked == True` → dangerous code detected → stop immediately

7. **Self-correction loop** (up to `SELF_CORRECTION_LOOPS` times, default 3):
   - Sends the failed code + error message back to GPT-4o with a "fix this" prompt
   - Runs the fixed code again
   - If fixed → done; if still failing → try again

8. **Records correction metrics** — how many loops were needed (Prometheus histogram)

9. **Writes to AgentState** — `state["code"] = final_code`

### The System Prompts — Explained

**Initial coding prompt:**
```python
SYSTEM_PROMPT = """You are an expert Python coder.
Given a task description and supporting research, write clean, production-quality Python code.

Rules:
- Output ONLY valid Python code — no markdown fences, no explanations.
- Include docstrings for all functions and classes.
- Handle edge cases and include type hints.
- Do NOT use dangerous imports (os.system, subprocess, eval, exec, open for writes).
- The code must be self-contained and runnable as a standalone script.
"""
```

| Line | Why it's there |
|---|---|
| `"Output ONLY valid Python code"` | GPT-4o loves to add "Here is the code:" before the code block — this breaks the executor which expects pure Python |
| `"Include docstrings for all functions"` | Forces GPT-4o to write self-documenting code — the Reviewer checks for this |
| `"Handle edge cases and include type hints"` | Pre-emptively addresses the most common reviewer rejections |
| `"Do NOT use dangerous imports"` | Defense in depth — the sandbox also blocks these, but two layers of protection is better than one |
| `"self-contained and runnable as a standalone script"` | Ensures the code can actually be executed in the subprocess without needing external setup |

**Self-correction prompt:**
```python
CORRECTION_PROMPT = """The code you generated produced an error when executed.

Original code:
```python
{code}
```

Error output:
```
{error}
```

Fix the code so it runs without errors. Output ONLY the corrected Python code — no explanations.
"""
```

The correction prompt is critical: it shows GPT-4o both the broken code AND the exact error message. This is far more effective than saying "your code is wrong" — GPT-4o can read a Python traceback and understand exactly what went wrong.

### The Self-Correction Loop — ASCII Flowchart

```
                    ┌─────────────────────┐
                    │  Generate initial   │
                    │  code with GPT-4o   │
                    └──────────┬──────────┘
                               │
                               ▼
                    ┌─────────────────────┐
                    │  Run code in        │
                    │  sandbox (30s limit)│
                    └──────────┬──────────┘
                               │
               ┌───────────────┴───────────────┐
               │                               │
         exit_code == 0                  exit_code != 0
         (SUCCESS)                         (FAILURE)
               │                               │
               ▼                               │
         ┌──────────┐               ┌──────────▼──────────┐
         │  Write   │               │ corrections_made <  │
         │ code to  │               │  SELF_CORRECTION_   │
         │  state   │               │       LOOPS?        │
         └────┬─────┘               └──────────┬──────────┘
              │                                │
              │                    ┌───────────┴───────────┐
              │                    │                       │
              │                   YES                      NO
              │                    │                       │
              │         ┌──────────▼──────────┐    ┌──────▼──────┐
              │         │ Send code + error   │    │  Log error  │
              │         │ to GPT-4o:          │    │  Write best │
              │         │ "Fix this code"     │    │  code found │
              │         └──────────┬──────────┘    └──────┬──────┘
              │                    │                       │
              │         ┌──────────▼──────────┐           │
              │         │  Get corrected code  │           │
              │         │  corrections_made++  │           │
              │         └──────────┬──────────┘           │
              │                    │                       │
              │                    └──── loop back ────────┘
              │                         to "Run code"
              │
              ▼
      ┌───────────────┐
      │  To Reviewer  │
      └───────────────┘
```

**Each decision point:**
- `exit_code == 0`: Subprocess exited cleanly — code ran without Python errors
- `exit_code != 0`: Python raised an exception, syntax error, or import error — stderr has the details
- `blocked == True`: Safety check caught a dangerous import — do not retry, record the block reason
- `timed_out == True`: Code ran for 30 seconds without finishing — likely an infinite loop; kill process, do not retry (timeout is a permanent failure — retrying the same code will time out again)
- `corrections_made < SELF_CORRECTION_LOOPS`: We have budget for another fix attempt

**What happens when max loops reached without success:**
- The best code produced (even if it failed) is written to `state["code"]`
- An error is recorded in `state["errors"]`
- The code still goes to the Reviewer — who will return NEEDS_REVISION
- The iteration counter prevents infinite cycling

### What This Agent Produces

**Example output (written to `AgentState.code`):**
```python
"""
Script to read a CSV file and compute column averages.
"""
import pandas as pd
from pathlib import Path


def compute_column_averages(filepath: str) -> dict[str, float]:
    """
    Read a CSV file and compute the mean of each numeric column.

    Args:
        filepath: Path to the input CSV file.

    Returns:
        Dictionary mapping column name to its mean value.

    Raises:
        FileNotFoundError: If the CSV file does not exist.
        ValueError: If the file has no numeric columns.
    """
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {filepath}")

    df = pd.read_csv(path)
    numeric_cols = df.select_dtypes(include="number")

    if numeric_cols.empty:
        raise ValueError("No numeric columns found in the CSV file.")

    return numeric_cols.mean().to_dict()


def save_averages(averages: dict[str, float], output_path: str) -> None:
    """Save column averages to a CSV file."""
    result_df = pd.DataFrame([averages])
    result_df.to_csv(output_path, index=False)


if __name__ == "__main__":
    averages = compute_column_averages("input.csv")
    save_averages(averages, "output.csv")
    print(f"Averages saved to output.csv: {averages}")
```

**Why this output format**: Pure Python source code with no markdown formatting. This is what gets saved to `state["code"]` and shown to the user in the final output. It's also what the Reviewer sees.

---

## Agent 4: Reviewer Agent

### Simple Explanation

The Reviewer is a senior engineer who reads the generated code and decides: is this good enough to ship, or does it need changes? If it needs changes, they write a specific list of what's wrong. If it's good, they sign off on it — and the system stores the solution in long-term memory for future reference.

*Like a building inspector: they arrive with a checklist, methodically check each item, and either stamp "APPROVED" or write up specific violations that must be fixed before re-inspection.*

### What the Reviewer Does — Step by Step

1. **Reads `state["code"]`**, **`state["task"]`**, and **`state["plan"]`** from AgentState

2. **Builds the review prompt** — combines task description + plan + code into a structured review request. The reviewer sees the code in context of what it was supposed to do.

3. **Calls GPT-4o** with `temperature=0.0` — this is **deterministic mode**, meaning GPT-4o will give the same answer every time for the same input. We want consistent reviews, not random ones.

4. **Parses the verdict** — looks for either `"VERDICT: APPROVED"` or `"VERDICT: NEEDS_REVISION"` in the response. If neither is found, defaults to NEEDS_REVISION for safety.

5. **If APPROVED**:
   - Calls `add_memory()` to save the task + solution to FAISS long-term memory
   - Writes `state["final_output"]` — the formatted response shown to the user
   - Sets `state["status"] = "approved"`

6. **If NEEDS_REVISION**:
   - Writes detailed feedback to `state["review"]`
   - Increments `state["iteration"]`
   - Sets `state["status"] = "needs_revision"`
   - LangGraph routes back to the Coder

7. **Records Prometheus metrics** — latency and token usage

### The System Prompt — Explained

```python
SYSTEM_PROMPT = """You are a senior code reviewer.
Review the provided Python code and give a structured verdict.

Evaluate these dimensions:
1. Correctness — does the code solve the stated task?
2. Edge cases — are boundary conditions handled?
3. Security — are there injection risks, unsafe operations, or exposed secrets?
4. Code quality — is it readable, maintainable, and follows Python best practices?

Output format (STRICT — no other text):

VERDICT: APPROVED
SUMMARY: <one sentence>

OR:

VERDICT: NEEDS_REVISION
ISSUES:
- <specific issue 1>
- <specific issue 2>
SUMMARY: <one sentence>
"""
```

| Line | Why it's there |
|---|---|
| `"senior code reviewer"` | Frames GPT-4o as an experienced engineer — it will apply higher standards than a junior reviewer |
| The 4 evaluation dimensions | Structures the review — without this, GPT-4o might focus on stylistic nitpicks and miss security issues |
| `temperature=0.0` (in code, not prompt) | Makes the verdict deterministic — same code → same verdict every time. Critical for a gating mechanism. |
| `"Output format (STRICT — no other text)"` | Forces machine-parseable output — the `_parse_verdict()` function searches for exact strings `"VERDICT: APPROVED"` and `"VERDICT: NEEDS_REVISION"` |
| Specific ISSUES format | Forces actionable, specific feedback — "Missing error handling for FileNotFoundError" is fixable; "Could be better" is not |

### What the Reviewer Produces

**Example: APPROVED**
```
VERDICT: APPROVED
SUMMARY: Code correctly implements CSV reading with proper error handling, type hints, and edge case coverage.
```

**Example: NEEDS_REVISION**
```
VERDICT: NEEDS_REVISION
ISSUES:
- No error handling for pandas EmptyDataError when CSV has no rows
- Return type annotation missing on save_averages() function
- No validation that output_path parent directory exists before writing
SUMMARY: Code needs error handling improvements and minor type annotation fixes.
```

**Why this format**: The structured format is designed for two audiences — the parser (looks for VERDICT: keyword) and the Coder (reads the ISSUES list to know exactly what to fix). A free-form paragraph would be harder to parse and less actionable.

### The FAISS Memory Write — Why Here?

The Reviewer is the only agent that writes to FAISS long-term memory — and only on APPROVED. This is intentional:

- **Only approved solutions are worth saving**: We don't want to pollute long-term memory with failed code
- **The Reviewer is the quality gate**: It's the only agent with the full picture — task + plan + final code + review
- **Future sessions benefit**: The next time someone asks a similar task, the Planner queries FAISS and finds this approved solution as context

---

## Cross-Agent: Why GPT-4o Has Different Settings Per Agent

| Agent | Temperature | Why |
|---|---|---|
| Planner | 0.1 | Slightly creative (explores different decompositions) but mostly deterministic |
| Researcher | 0.1 | Factual synthesis — low randomness reduces hallucination in research |
| Coder | 0.1 | Code must be consistent and correct — not creative |
| Reviewer | **0.0** | Reviews must be deterministic — same code must always get the same verdict |

*Temperature is like a dial from "robot" (0.0) to "jazz musician" (1.0+). For structured tasks like code review, you want the robot. For creative writing, you want the jazz musician.*

---

## Key Takeaways

- **Each agent has a single, focused responsibility** — this specialisation is the core reason multi-agent systems outperform single-prompt approaches.
- **System prompts are the primary way to shape agent behaviour** — each word is deliberate; "senior code reviewer" produces better output than "code reviewer."
- **Temperature = 0.0 for the Reviewer** is a design decision: gating mechanisms must be deterministic, not random.
- **The self-correction loop is not magic** — it works because we give GPT-4o the *exact error message* from the actual execution, not a vague "it didn't work."
- **Only approved solutions enter long-term memory** — quality gates at the Reviewer prevent polluting FAISS with bad outputs.
