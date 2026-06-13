"""
tests/test_api.py
Integration tests for the FastAPI application.
The pipeline and memory layers are mocked — no real credentials required.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from graph.state import AgentState


# ---------------------------------------------------------------------------
# App fixture with all external dependencies patched
# ---------------------------------------------------------------------------


def _mock_state(
    session_id: str = "test-session",
    status: str = "approved",
) -> AgentState:
    return AgentState(
        task="Write a Python sort function",
        plan=["Define function", "Use sorted()"],
        research="Use Python's built-in sorted() function.",
        code="def sort_list(lst): return sorted(lst)",
        review="VERDICT: APPROVED\nSUMMARY: Clean and correct.",
        final_output="# Task Completed\n```python\ndef sort_list(lst): return sorted(lst)\n```",
        iteration=1,
        errors=[],
        thought_trace=[{"agent": "planner", "thought": "Breaking into steps", "timestamp": "2024-01-01T00:00:00"}],
        session_id=session_id,
        tool_calls=[],
        status=status,
    )


@pytest.fixture
def client():
    """TestClient with pipeline and memory mocked."""
    with (
        patch("memory.faiss_memory.load_index"),
        patch("memory.faiss_memory.save_index"),
        patch("monitoring.metrics.start_metrics_server"),
        patch("config.config.Settings.validate_openai_key", return_value="test-key"),
    ):
        from api.main import app
        with TestClient(app) as c:
            yield c


# ---------------------------------------------------------------------------
# POST /api/v1/task
# ---------------------------------------------------------------------------


class TestPostTask:
    @patch("api.routes.run_pipeline")
    @patch("api.routes.save_context", new_callable=AsyncMock)
    def test_submit_task_returns_200(self, mock_save, mock_pipeline, client):
        mock_pipeline.return_value = _mock_state()

        response = client.post(
            "/api/v1/task",
            json={"task": "Write a Python sort function"},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "approved"
        assert "final_output" in body
        assert "session_id" in body
        assert isinstance(body["thought_trace"], list)

    @patch("api.routes.run_pipeline")
    @patch("api.routes.save_context", new_callable=AsyncMock)
    def test_submit_task_uses_provided_session_id(self, mock_save, mock_pipeline, client):
        mock_pipeline.return_value = _mock_state(session_id="my-session-42")

        response = client.post(
            "/api/v1/task",
            json={"task": "Write a function", "session_id": "my-session-42"},
        )

        assert response.status_code == 200
        assert response.json()["session_id"] == "my-session-42"

    def test_submit_task_rejects_empty_task(self, client):
        response = client.post("/api/v1/task", json={"task": ""})
        assert response.status_code == 422  # Pydantic validation error

    @patch("api.routes.run_pipeline", side_effect=RuntimeError("LLM exploded"))
    def test_submit_task_returns_500_on_pipeline_error(self, mock_pipeline, client):
        response = client.post("/api/v1/task", json={"task": "Some task"})
        assert response.status_code == 500


# ---------------------------------------------------------------------------
# GET /api/v1/task/{session_id}
# ---------------------------------------------------------------------------


class TestGetTask:
    @patch("api.routes.get_context", new_callable=AsyncMock)
    def test_get_existing_session(self, mock_get, client):
        mock_get.return_value = {
            "status": "approved",
            "final_output": "Done.",
            "thought_trace": [],
            "tool_calls": [],
            "iteration": 1,
            "errors": [],
        }

        response = client.get("/api/v1/task/test-session-001")
        assert response.status_code == 200
        assert response.json()["status"] == "approved"

    @patch("api.routes.get_context", new_callable=AsyncMock, return_value=None)
    def test_get_missing_session_returns_404(self, mock_get, client):
        response = client.get("/api/v1/task/nonexistent-session")
        assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /api/v1/health
# ---------------------------------------------------------------------------


class TestHealthCheck:
    def test_health_returns_ok(self, client):
        with patch("api.routes._get_client", new_callable=AsyncMock) as mock_client:
            mock_redis = AsyncMock()
            mock_client.return_value = mock_redis

            response = client.get("/api/v1/health")

        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert "redis_connected" in body
        assert "faiss_index_size" in body
        assert "uptime_seconds" in body


# ---------------------------------------------------------------------------
# WebSocket /api/v1/task/stream
# ---------------------------------------------------------------------------


class TestWebSocketStream:
    @patch("api.routes.stream_pipeline")
    def test_websocket_streams_messages(self, mock_stream, client):
        async def _fake_stream(task, session_id):
            yield {
                "type": "thought",
                "agent": "planner",
                "content": "Breaking task into steps",
                "timestamp": "2024-01-01T00:00:00",
            }
            yield {
                "type": "final",
                "agent": "system",
                "content": "# Done",
                "timestamp": "2024-01-01T00:01:00",
            }

        mock_stream.return_value = _fake_stream("test", "sess")

        with client.websocket_connect("/api/v1/task/stream") as ws:
            ws.send_text(json.dumps({"task": "Write a sort function"}))

            messages = []
            # Read until we get the 'final' message or max attempts
            for _ in range(10):
                try:
                    raw = ws.receive_text()
                    msg = json.loads(raw)
                    messages.append(msg)
                    if msg.get("type") == "final":
                        break
                except Exception:
                    break

        assert any(m["type"] == "thought" for m in messages)
        assert any(m["type"] == "final" for m in messages)

    def test_websocket_rejects_invalid_json(self, client):
        with client.websocket_connect("/api/v1/task/stream") as ws:
            ws.send_text("not-valid-json")
            raw = ws.receive_text()
            msg = json.loads(raw)
            assert msg["type"] == "error"
