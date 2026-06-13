"""
api/schemas.py
Pydantic request/response models for the FastAPI application.
"""

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class TaskRequest(BaseModel):
    """Payload for POST /api/v1/task and WebSocket task submission."""

    task: str = Field(
        ...,
        min_length=1,
        max_length=4000,
        description="The task or question for the multi-agent pipeline to solve.",
        examples=["Write a Python function to sort a list of dictionaries by a key"],
    )
    session_id: Optional[str] = Field(
        default=None,
        description=(
            "Optional session ID for memory continuity. "
            "A new UUID is generated automatically if omitted."
        ),
    )


class TaskResponse(BaseModel):
    """Response payload for POST /api/v1/task."""

    session_id: str = Field(..., description="Session identifier for follow-up queries.")
    status: str = Field(..., description="Final pipeline status (approved / failed / etc.).")
    final_output: str = Field(..., description="The synthesised final answer from the pipeline.")
    thought_trace: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Full reasoning trace — one entry per agent thought.",
    )
    tool_calls: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Log of every tool call made during the pipeline.",
    )
    iterations: int = Field(..., description="Number of planner→reviewer loop iterations.")
    errors: list[str] = Field(
        default_factory=list,
        description="Non-fatal errors encountered during execution.",
    )


class StreamMessage(BaseModel):
    """
    A single message pushed over the WebSocket connection.
    type is one of: thought | tool_call | agent_update | final | error
    """

    type: Literal["thought", "tool_call", "agent_update", "final", "error"]
    agent: str = Field(..., description="Name of the agent that produced this message.")
    content: str = Field(..., description="Message payload (thought text, tool output, etc.).")
    timestamp: str = Field(
        default_factory=lambda: datetime.utcnow().isoformat(),
        description="ISO-8601 UTC timestamp.",
    )


class HealthResponse(BaseModel):
    """Response for GET /api/v1/health."""

    status: str
    redis_connected: bool
    faiss_index_size: int
    uptime_seconds: float
