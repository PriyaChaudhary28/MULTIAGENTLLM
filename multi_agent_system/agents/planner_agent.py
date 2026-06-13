"""
agents/planner_agent.py
Breaks the user task into an ordered list of subtasks using GPT-4o.
Retrieves relevant past context from FAISS before planning.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config.config import get_settings
from graph.state import AgentState
from memory.faiss_memory import search_memory
from monitoring.metrics import agent_latency, agent_tokens

logger = logging.getLogger(__name__)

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


def _build_llm() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        openai_api_key=settings.openai_api_key,
        model=settings.openai_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens_per_agent,
    )


def _parse_plan(raw: str) -> list[str]:
    """Extract numbered lines from the LLM response."""
    steps: list[str] = []
    for line in raw.strip().splitlines():
        stripped = line.strip()
        # Accept lines like "1. Do X" or "1) Do X"
        for sep in (". ", ") "):
            if len(stripped) > 2 and stripped[0].isdigit() and sep in stripped:
                _, _, content = stripped.partition(sep)
                if content.strip():
                    steps.append(content.strip())
                break
        else:
            # Fallback: accept non-empty lines that don't look like headers
            if stripped and not stripped.startswith("#"):
                steps.append(stripped)
    return steps or [raw.strip()]


def run_planner(state: AgentState) -> AgentState:
    """
    LangGraph node: plan the user task.
    Mutates and returns the state dict.
    """
    settings = get_settings()
    task = state["task"]
    session_id = state["session_id"]

    # Retrieve relevant past memories to improve planning
    past_memories = search_memory(query=task, top_k=3)
    memory_context = ""
    if past_memories:
        snippets = [f"- {m['content'][:200]}" for m in past_memories]
        memory_context = (
            "\n\nRelevant past context:\n" + "\n".join(snippets)
        )

    human_content = f"Task: {task}{memory_context}"

    start = time.perf_counter()
    try:
        llm = _build_llm()
        response = llm.invoke(
            [
                SystemMessage(content=SYSTEM_PROMPT),
                HumanMessage(content=human_content),
            ]
        )
        raw_plan: str = response.content  # type: ignore[assignment]
        token_usage: dict[str, Any] = response.response_metadata.get("token_usage", {})
    except Exception as exc:
        logger.error("Planner LLM call failed: %s", exc)
        raw_plan = f"1. {task}"
        token_usage = {}
        state["errors"].append(f"Planner error: {exc}")

    elapsed = time.perf_counter() - start

    # Record Prometheus metrics
    agent_latency.labels(agent="planner").observe(elapsed)
    tokens_used = token_usage.get("total_tokens", 0)
    if tokens_used:
        agent_tokens.labels(agent="planner").inc(tokens_used)

    plan = _parse_plan(raw_plan)

    # Append thought trace entry
    state["thought_trace"].append(
        {
            "agent": "planner",
            "thought": f"Breaking task into {len(plan)} subtasks.",
            "plan": plan,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "latency_seconds": round(elapsed, 3),
            "tokens_used": tokens_used,
        }
    )

    state["plan"] = plan
    state["status"] = "planning_complete"
    logger.info("Planner produced %d steps in %.2fs", len(plan), elapsed)
    return state
