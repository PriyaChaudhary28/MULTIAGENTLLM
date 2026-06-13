"""
agents/coder_agent.py
Generates Python code from the research + plan, then validates it by running
it in the sandboxed executor. On failure, attempts self-correction up to
SELF_CORRECTION_LOOPS times before giving up.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config.config import get_settings
from graph.state import AgentState
from monitoring.metrics import agent_latency, agent_tokens, correction_loops
from tools.code_executor_tool import execute_code

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are an expert Python coder.
Given a task description and supporting research, write clean, production-quality Python code.

Rules:
- Output ONLY valid Python code — no markdown fences, no explanations.
- Include docstrings for all functions and classes.
- Handle edge cases and include type hints.
- Do NOT use dangerous imports (os.system, subprocess, eval, exec, open for writes).
- The code must be self-contained and runnable as a standalone script.
"""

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


def _build_llm() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        openai_api_key=settings.openai_api_key,
        model=settings.openai_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens_per_agent,
    )


def _extract_code(raw: str) -> str:
    """Strip markdown fences from LLM output if present."""
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        # Remove opening fence (e.g. ```python or ```)
        lines = lines[1:]
        # Remove closing fence
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return raw


def run_coder(state: AgentState) -> AgentState:
    """
    LangGraph node: generate code, execute it, and self-correct on failure.
    """
    settings = get_settings()
    max_corrections = settings.self_correction_loops
    plan = state["plan"]
    research = state["research"]
    task = state["task"]

    llm = _build_llm()
    total_tokens = 0
    corrections_made = 0
    start = time.perf_counter()

    # ---- Initial code generation ----
    plan_text = "\n".join(f"{i + 1}. {step}" for i, step in enumerate(plan))
    initial_prompt = (
        f"Task: {task}\n\n"
        f"Plan:\n{plan_text}\n\n"
        f"Research:\n{research}\n\n"
        "Write the complete Python implementation."
    )

    try:
        response = llm.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=initial_prompt),
            ]
        )
        raw_code: str = response.content  # type: ignore[assignment]
        token_usage: dict[str, Any] = response.response_metadata.get("token_usage", {})
        total_tokens += token_usage.get("total_tokens", 0)
    except Exception as exc:
        logger.error("Coder initial LLM call failed: %s", exc)
        state["errors"].append(f"Coder generation error: {exc}")
        state["code"] = f"# Code generation failed: {exc}"
        state["status"] = "coding_complete"
        return state

    code = _extract_code(raw_code)

    state["thought_trace"].append(
        {
            "agent": "coder",
            "thought": "Generated initial code. Running in sandbox.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "attempt": 1,
        }
    )

    # ---- Execute + self-correction loop ----
    for attempt in range(max_corrections + 1):
        exec_result: Any = execute_code.invoke({"code": code})
        state["tool_calls"].append(
            {
                "tool": "execute_code",
                "input": f"attempt {attempt + 1}",
                "output": {
                    "exit_code": exec_result["exit_code"],
                    "timed_out": exec_result["timed_out"],
                    "blocked": exec_result["blocked"],
                },
            }
        )

        # Success path
        if exec_result["exit_code"] == 0 and not exec_result["timed_out"]:
            logger.info(
                "Code executed successfully on attempt %d (%.2fs)",
                attempt + 1,
                time.perf_counter() - start,
            )
            break

        # Blocked by safety check — do not retry
        if exec_result.get("blocked"):
            state["errors"].append(f"Code blocked: {exec_result['block_reason']}")
            logger.warning("Code execution blocked: %s", exec_result["block_reason"])
            break

        # Failure path — attempt self-correction
        if attempt >= max_corrections:
            logger.warning("Coder: max corrections (%d) reached.", max_corrections)
            state["errors"].append(
                f"Code failed after {max_corrections} correction attempts."
            )
            break

        corrections_made += 1
        error_output = exec_result.get("stderr") or exec_result.get("stdout") or "Unknown error"
        logger.info("Coder: self-correction attempt %d/%d", corrections_made, max_corrections)

        state["thought_trace"].append(
            {
                "agent": "coder",
                "thought": f"Execution failed. Self-correction attempt {corrections_made}.",
                "error": error_output[:500],
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "attempt": attempt + 2,
            }
        )

        correction_msg = CORRECTION_PROMPT.format(code=code, error=error_output[:1000])
        try:
            fix_response = llm.invoke(
                [
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=correction_msg),
                ]
            )
            raw_fixed: str = fix_response.content  # type: ignore[assignment]
            fix_tokens: dict[str, Any] = fix_response.response_metadata.get("token_usage", {})
            total_tokens += fix_tokens.get("total_tokens", 0)
            code = _extract_code(raw_fixed)
        except Exception as exc:
            logger.error("Coder correction LLM call failed: %s", exc)
            state["errors"].append(f"Coder correction error: {exc}")
            break

    elapsed = time.perf_counter() - start

    # Record Prometheus metrics
    agent_latency.labels(agent="coder").observe(elapsed)
    if total_tokens:
        agent_tokens.labels(agent="coder").inc(total_tokens)
    correction_loops.labels(agent="coder").observe(corrections_made)

    state["thought_trace"].append(
        {
            "agent": "coder",
            "thought": f"Coding complete. Corrections made: {corrections_made}.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "latency_seconds": round(elapsed, 3),
            "tokens_used": total_tokens,
            "corrections": corrections_made,
        }
    )

    state["code"] = code
    state["status"] = "coding_complete"
    return state
