"""
agents/researcher_agent.py
Researches each subtask from the plan using GPT-4o + DuckDuckGo web search.
Stores results in Redis short-term memory.
"""

import logging
import time
from datetime import datetime, timezone
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from config.config import get_settings
from graph.state import AgentState
from memory.redis_memory import save_context
from monitoring.metrics import agent_latency, agent_tokens
from tools.web_search_tool import format_search_results, web_search

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a research agent.
You will receive a software engineering subtask and web search results relevant to it.
Synthesise the information into a concise, factual technical summary.

Rules:
- Be specific and technical.
- Include relevant code patterns, best practices, or library APIs when found.
- Cite sources by URL when relevant.
- Keep each subtask summary under 300 words.
"""


def _build_llm() -> ChatOpenAI:
    settings = get_settings()
    return ChatOpenAI(
        openai_api_key=settings.openai_api_key,
        model=settings.openai_model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens_per_agent,
    )


async def run_researcher(state: AgentState) -> AgentState:
    """
    LangGraph node: research each subtask and build a combined summary.
    Uses web_search for each subtask, then asks GPT-4o to synthesise.
    """
    plan = state["plan"]
    session_id = state["session_id"]
    task = state["task"]

    if not plan:
        state["research"] = "No plan available for research."
        state["status"] = "research_complete"
        return state

    llm = _build_llm()
    subtask_summaries: list[str] = []
    total_tokens = 0
    start = time.perf_counter()

    for i, subtask in enumerate(plan):
        # Web search for this subtask
        try:
            search_results: Any = web_search.invoke(
                {"query": f"{task} {subtask}", "max_results": 5}
            )
            state["tool_calls"].append(
                {
                    "tool": "web_search",
                    "input": subtask,
                    "output": f"{len(search_results)} results",
                }
            )
        except Exception as exc:
            logger.warning("Web search failed for subtask %d: %s", i + 1, exc)
            search_results = []

        formatted = format_search_results(search_results)

        # Ask LLM to synthesise
        prompt = (
            f"Subtask: {subtask}\n\n"
            f"Web search results:\n{formatted}\n\n"
            "Write a concise technical summary for this subtask."
        )
        try:
            response = llm.invoke(
                [
                    SystemMessage(content=SYSTEM_PROMPT),
                    HumanMessage(content=prompt),
                ]
            )
            summary: str = response.content  # type: ignore[assignment]
            token_usage: dict[str, Any] = response.response_metadata.get("token_usage", {})
            total_tokens += token_usage.get("total_tokens", 0)
        except Exception as exc:
            logger.error("Research LLM call failed for subtask %d: %s", i + 1, exc)
            summary = f"Research unavailable for: {subtask}"
            state["errors"].append(f"Researcher error (subtask {i + 1}): {exc}")

        subtask_summaries.append(f"### {i + 1}. {subtask}\n{summary}")

    elapsed = time.perf_counter() - start
    combined_research = "\n\n".join(subtask_summaries)

    # Persist to Redis (TTL 1 hour)
    await save_context(session_id, "research", combined_research, ttl=3600)

    # Record Prometheus metrics
    agent_latency.labels(agent="researcher").observe(elapsed)
    if total_tokens:
        agent_tokens.labels(agent="researcher").inc(total_tokens)

    state["thought_trace"].append(
        {
            "agent": "researcher",
            "thought": f"Researched {len(plan)} subtasks.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "latency_seconds": round(elapsed, 3),
            "tokens_used": total_tokens,
        }
    )

    state["research"] = combined_research
    state["status"] = "research_complete"
    logger.info("Researcher completed in %.2fs (%d tokens)", elapsed, total_tokens)
    return state
