"""
agents/reviewer_agent.py
Reviews the generated code for correctness, edge cases, security, and quality.
Returns APPROVED or NEEDS_REVISION with specific feedback.
On APPROVED, stores the result in FAISS long-term memory.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config.config import get_settings
from graph.state import AgentState
from memory.faiss_memory import add_memory
from monitoring.metrics import agent_latency, agent_tokens

logger = logging.getLogger(__name__)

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


def _build_llm() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        openai_api_key=settings.openai_api_key,
        model=settings.openai_model,
        temperature=0.0,  # deterministic for reviews
        max_tokens=settings.max_tokens_per_agent,
    )


def _parse_verdict(raw: str) -> tuple[str, str]:
    """
    Parse the LLM response and return (verdict, feedback).
    verdict is "APPROVED" or "NEEDS_REVISION".
    """
    raw = raw.strip()
    if "VERDICT: APPROVED" in raw:
        return "APPROVED", raw
    if "VERDICT: NEEDS_REVISION" in raw:
        return "NEEDS_REVISION", raw
    # Fallback: if unclear, treat as NEEDS_REVISION for safety
    return "NEEDS_REVISION", f"Unclear review output:\n{raw}"


def run_reviewer(state: AgentState) -> AgentState:
    """
    LangGraph node: review the generated code.
    - APPROVED  → write to FAISS memory, mark done
    - NEEDS_REVISION → increment iteration, route back to coder
    """
    settings = get_settings()
    code = state["code"]
    task = state["task"]
    plan = state["plan"]
    session_id = state["session_id"]
    iteration = state.get("iteration", 0)

    plan_text = "\n".join(f"{i + 1}. {step}" for i, step in enumerate(plan))
    review_prompt = (
        f"Task description:\n{task}\n\n"
        f"Implementation plan:\n{plan_text}\n\n"
        f"Code to review:\n```python\n{code}\n```\n\n"
        "Provide your review verdict."
    )

    start = time.perf_counter()
    try:
        llm = _build_llm()
        response = llm.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=review_prompt),
            ]
        )
        raw_review: str = response.content  # type: ignore[assignment]
        token_usage: dict[str, Any] = response.response_metadata.get("token_usage", {})
    except Exception as exc:
        logger.error("Reviewer LLM call failed: %s", exc)
        raw_review = "VERDICT: NEEDS_REVISION\nISSUES:\n- Review failed due to LLM error\nSUMMARY: Review error."
        token_usage = {}
        state["errors"].append(f"Reviewer error: {exc}")

    elapsed = time.perf_counter() - start
    verdict, feedback = _parse_verdict(raw_review)

    # Record Prometheus metrics
    agent_latency.labels(agent="reviewer").observe(elapsed)
    tokens_used = token_usage.get("total_tokens", 0)
    if tokens_used:
        agent_tokens.labels(agent="reviewer").inc(tokens_used)

    state["thought_trace"].append(
        {
            "agent": "reviewer",
            "thought": f"Review verdict: {verdict}",
            "feedback": feedback,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "latency_seconds": round(elapsed, 3),
            "tokens_used": tokens_used,
            "iteration": iteration,
        }
    )

    state["review"] = feedback
    state["iteration"] = iteration + 1

    if verdict == "APPROVED":
        # Persist approved solution to FAISS for future sessions
        try:
            add_memory(
                text=f"Task: {task}\n\nSolution:\n{code}",
                metadata={
                    "session_id": session_id,
                    "task": task[:200],
                    "verdict": "APPROVED",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )
        except Exception as exc:
            logger.warning("Failed to save approved solution to FAISS: %s", exc)

        state["final_output"] = (
            f"# Task Completed\n\n"
            f"**Task:** {task}\n\n"
            f"## Implementation\n```python\n{code}\n```\n\n"
            f"## Review\n{feedback}"
        )
        state["status"] = "approved"
        logger.info("Reviewer: APPROVED after %d iteration(s).", iteration + 1)
    else:
        state["status"] = "needs_revision"
        logger.info(
            "Reviewer: NEEDS_REVISION (iteration %d/%d).",
            iteration + 1,
            settings.max_iterations,
        )

    return state
