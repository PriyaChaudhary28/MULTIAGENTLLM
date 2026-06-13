"""
graph/pipeline.py
LangGraph pipeline wiring.

Flow:
  START → planner → researcher → coder → reviewer
                                    ↑           |
                                    |_NEEDS_REVISION (loop back when iteration < MAX)
                                                |
                                             APPROVED → END
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any

from langgraph.graph import END, START, StateGraph

from agents.coder_agent import run_coder
from agents.planner_agent import run_planner
from agents.researcher_agent import run_researcher
from agents.reviewer_agent import run_reviewer
from config.config import get_settings
from graph.state import AgentState
from monitoring.metrics import pipeline_runs

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Wrapper nodes — convert sync agents to the format LangGraph expects
# ---------------------------------------------------------------------------


def planner_node(state: AgentState) -> AgentState:
    return run_planner(state)


def researcher_node(state: AgentState) -> AgentState:
    """Run the async researcher synchronously inside the sync graph."""
    return asyncio.get_event_loop().run_until_complete(run_researcher(state))


def coder_node(state: AgentState) -> AgentState:
    return run_coder(state)


def reviewer_node(state: AgentState) -> AgentState:
    return run_reviewer(state)


# ---------------------------------------------------------------------------
# Conditional routing
# ---------------------------------------------------------------------------


def route_after_review(state: AgentState) -> str:
    """
    Decide where to go after the reviewer node.
    - APPROVED or iteration limit reached → END
    - NEEDS_REVISION within limit → back to coder
    """
    settings = get_settings()
    review = state.get("review", "")
    iteration = state.get("iteration", 0)

    if state["status"] == "approved":
        return END

    if iteration >= settings.max_iterations:
        logger.warning(
            "Max iterations (%d) reached without approval. Forcing END.",
            settings.max_iterations,
        )
        # Write a best-effort final output
        state["final_output"] = (
            f"# Task: {state['task']}\n\n"
            f"Max iterations reached. Best code produced:\n```python\n{state['code']}\n```\n\n"
            f"Last review:\n{review}"
        )
        state["status"] = "max_iterations_reached"
        return END

    return "coder"


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------


def build_graph() -> Any:
    """Assemble and compile the StateGraph."""
    graph = StateGraph(AgentState)

    graph.add_node("planner", planner_node)
    graph.add_node("researcher", researcher_node)
    graph.add_node("coder", coder_node)
    graph.add_node("reviewer", reviewer_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "researcher")
    graph.add_edge("researcher", "coder")
    graph.add_edge("coder", "reviewer")

    graph.add_conditional_edges(
        "reviewer",
        route_after_review,
        {END: END, "coder": "coder"},
    )

    return graph.compile()


# Compiled graph singleton
_compiled_graph = build_graph()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _initial_state(task: str, session_id: str) -> AgentState:
    return AgentState(
        task=task,
        plan=[],
        research="",
        code="",
        review="",
        final_output="",
        iteration=0,
        errors=[],
        thought_trace=[],
        session_id=session_id,
        tool_calls=[],
        status="pending",
    )


async def run_pipeline(task: str, session_id: str | None = None) -> AgentState:
    """
    Execute the full multi-agent pipeline and return the final AgentState.

    Args:
        task:       The user's task description.
        session_id: Existing session ID for memory continuity, or None to generate new.

    Returns:
        Completed AgentState with final_output populated.
    """
    if not session_id:
        session_id = str(uuid.uuid4())

    state = _initial_state(task, session_id)
    state["thought_trace"].append(
        {
            "agent": "system",
            "thought": "Pipeline started.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )

    try:
        # LangGraph's sync invoke runs synchronously in a thread pool when called
        # from an async context via run_in_executor
        loop = asyncio.get_event_loop()
        final_state: AgentState = await loop.run_in_executor(
            None, _compiled_graph.invoke, state
        )
        pipeline_runs.labels(status=final_state.get("status", "unknown")).inc()
        return final_state
    except Exception as exc:
        logger.exception("Pipeline execution failed: %s", exc)
        state["errors"].append(str(exc))
        state["status"] = "failed"
        state["final_output"] = f"Pipeline failed: {exc}"
        pipeline_runs.labels(status="failed").inc()
        return state


async def stream_pipeline(
    task: str, session_id: str | None = None
) -> AsyncGenerator[dict[str, Any], None]:
    """
    Async generator that streams thought_trace entries as the pipeline runs.

    Yields dicts compatible with the StreamMessage schema:
      {"type": str, "agent": str, "content": str, "timestamp": str}
    """
    if not session_id:
        session_id = str(uuid.uuid4())

    # Yield a "started" message immediately
    yield {
        "type": "agent_update",
        "agent": "system",
        "content": f"Pipeline started for session {session_id}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
    }

    # Run the full pipeline in a background task
    pipeline_task = asyncio.create_task(run_pipeline(task, session_id))

    # Poll the pipeline task while streaming intermediate state
    # (LangGraph's sync graph doesn't natively support streaming per-node,
    # so we yield the final thought_trace entries at completion.)
    final_state: AgentState = await pipeline_task

    # Stream each thought trace entry
    for entry in final_state.get("thought_trace", []):
        yield {
            "type": "thought",
            "agent": entry.get("agent", "unknown"),
            "content": entry.get("thought", ""),
            "timestamp": entry.get("timestamp", datetime.now(timezone.utc).isoformat()),
        }
        await asyncio.sleep(0)  # yield control to event loop

    # Final result message
    yield {
        "type": "final",
        "agent": "system",
        "content": final_state.get("final_output", ""),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "status": final_state.get("status", "unknown"),
        "iterations": final_state.get("iteration", 0),
        "errors": final_state.get("errors", []),
    }
