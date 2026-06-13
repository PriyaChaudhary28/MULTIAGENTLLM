"""
api/routes.py
REST and WebSocket endpoints for the Multi-Agent system.

Endpoints:
  POST   /api/v1/task               — run full pipeline, return TaskResponse
  GET    /api/v1/task/{session_id}  — retrieve saved session results from Redis
  WS     /api/v1/task/stream        — stream thought_trace in real-time
  GET    /api/v1/health             — service health check
"""

import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from api.schemas import HealthResponse, StreamMessage, TaskRequest, TaskResponse
from graph.pipeline import run_pipeline, stream_pipeline
from memory.faiss_memory import index_size
from memory.redis_memory import get_all_context, get_context, save_context
from monitoring.metrics import active_websockets

logger = logging.getLogger(__name__)
router = APIRouter()

# Record startup time for uptime calculation
_START_TIME = time.time()


# ---------------------------------------------------------------------------
# POST /api/v1/task — synchronous pipeline execution
# ---------------------------------------------------------------------------


@router.post("/api/v1/task", response_model=TaskResponse, summary="Submit a task")
async def submit_task(request: TaskRequest) -> TaskResponse:
    """
    Run the full multi-agent pipeline (planner → researcher → coder → reviewer)
    and return the complete result once finished.
    """
    session_id = request.session_id or str(uuid.uuid4())
    logger.info("Received task for session %s: %.80s", session_id, request.task)

    try:
        final_state = await run_pipeline(task=request.task, session_id=session_id)
    except Exception as exc:
        logger.exception("Pipeline error for session %s: %s", session_id, exc)
        raise HTTPException(status_code=500, detail=f"Pipeline execution failed: {exc}") from exc

    # Persist the result to Redis for later retrieval (TTL 24 hours)
    await save_context(
        session_id,
        "result",
        {
            "status": final_state.get("status", "unknown"),
            "final_output": final_state.get("final_output", ""),
            "thought_trace": final_state.get("thought_trace", []),
            "tool_calls": final_state.get("tool_calls", []),
            "iteration": final_state.get("iteration", 0),
            "errors": final_state.get("errors", []),
        },
        ttl=86400,
    )

    return TaskResponse(
        session_id=session_id,
        status=final_state.get("status", "unknown"),
        final_output=final_state.get("final_output", ""),
        thought_trace=final_state.get("thought_trace", []),
        tool_calls=final_state.get("tool_calls", []),
        iterations=final_state.get("iteration", 0),
        errors=final_state.get("errors", []),
    )


# ---------------------------------------------------------------------------
# GET /api/v1/task/{session_id} — retrieve past results
# ---------------------------------------------------------------------------


@router.get(
    "/api/v1/task/{session_id}",
    response_model=TaskResponse,
    summary="Retrieve task result by session ID",
)
async def get_task_result(session_id: str) -> TaskResponse:
    """
    Return the saved result for a previous pipeline run.
    Looks up the result from Redis short-term memory.
    """
    stored = await get_context(session_id, "result")
    if stored is None:
        raise HTTPException(
            status_code=404,
            detail=f"No result found for session '{session_id}'. "
            "Sessions expire after 24 hours.",
        )

    return TaskResponse(
        session_id=session_id,
        status=stored.get("status", "unknown"),
        final_output=stored.get("final_output", ""),
        thought_trace=stored.get("thought_trace", []),
        tool_calls=stored.get("tool_calls", []),
        iterations=stored.get("iteration", 0),
        errors=stored.get("errors", []),
    )


# ---------------------------------------------------------------------------
# WebSocket /api/v1/task/stream — real-time streaming
# ---------------------------------------------------------------------------


@router.websocket("/api/v1/task/stream")
async def task_stream(websocket: WebSocket) -> None:
    """
    WebSocket endpoint for real-time pipeline streaming.

    Client sends: {"task": "...", "session_id": "optional-uuid"}
    Server streams: StreamMessage JSON objects until the pipeline completes.
    """
    await websocket.accept()
    active_websockets.inc()
    logger.info("WebSocket connection opened.")

    try:
        # Receive the task request
        raw = await websocket.receive_text()
        try:
            data: dict[str, Any] = json.loads(raw)
            task: str = data.get("task", "").strip()
            session_id: str = data.get("session_id") or str(uuid.uuid4())
        except (json.JSONDecodeError, AttributeError):
            await websocket.send_json(
                StreamMessage(
                    type="error",
                    agent="system",
                    content="Invalid JSON payload. Expected: {\"task\": \"...\"}",
                ).model_dump()
            )
            return

        if not task:
            await websocket.send_json(
                StreamMessage(
                    type="error",
                    agent="system",
                    content="'task' field is required and must not be empty.",
                ).model_dump()
            )
            return

        # Stream pipeline progress
        async for message in stream_pipeline(task=task, session_id=session_id):
            msg_type = message.get("type", "thought")

            # Map type to StreamMessage literal
            if msg_type not in ("thought", "tool_call", "agent_update", "final", "error"):
                msg_type = "thought"

            payload = StreamMessage(
                type=msg_type,  # type: ignore[arg-type]
                agent=message.get("agent", "system"),
                content=str(message.get("content", "")),
                timestamp=message.get("timestamp", ""),
            )
            await websocket.send_json(payload.model_dump())

    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected.")
    except Exception as exc:
        logger.error("WebSocket error: %s", exc)
        try:
            await websocket.send_json(
                StreamMessage(
                    type="error",
                    agent="system",
                    content=f"Server error: {exc}",
                ).model_dump()
            )
        except Exception:
            pass
    finally:
        active_websockets.dec()


# ---------------------------------------------------------------------------
# GET /api/v1/health — service health check
# ---------------------------------------------------------------------------


@router.get("/api/v1/health", response_model=HealthResponse, summary="Health check")
async def health_check() -> HealthResponse:
    """Return service health, Redis connectivity, and FAISS index statistics."""
    from memory.redis_memory import _get_client  # avoid circular import at module level

    redis_ok = False
    try:
        client = await _get_client()
        redis_ok = client is not None
    except Exception:
        redis_ok = False

    return HealthResponse(
        status="ok",
        redis_connected=redis_ok,
        faiss_index_size=index_size(),
        uptime_seconds=round(time.time() - _START_TIME, 1),
    )
