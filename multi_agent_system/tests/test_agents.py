"""
tests/test_agents.py
Unit tests for all 4 agents.
OpenAI API calls are fully mocked — no real credentials required.
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from graph.state import AgentState


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_state(**overrides) -> AgentState:
    state = AgentState(
        task="Write a Python function to reverse a string",
        plan=[],
        research="",
        code="",
        review="",
        final_output="",
        iteration=0,
        errors=[],
        thought_trace=[],
        session_id="test-session-001",
        tool_calls=[],
        status="pending",
    )
    state.update(overrides)
    return state


def _mock_llm_response(content: str, tokens: int = 100) -> MagicMock:
    response = MagicMock()
    response.content = content
    response.response_metadata = {"token_usage": {"total_tokens": tokens}}
    return response


# ---------------------------------------------------------------------------
# Planner Agent
# ---------------------------------------------------------------------------


class TestPlannerAgent:
    @patch("agents.planner_agent.ChatOpenAI")
    @patch("agents.planner_agent.search_memory", return_value=[])
    def test_planner_returns_list_of_steps(self, mock_memory, mock_llm_cls):
        plan_text = "1. Parse input string\n2. Use slicing\n3. Return result"
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response(plan_text)
        mock_llm_cls.return_value = mock_llm

        from agents.planner_agent import run_planner

        state = _base_state()
        result = run_planner(state)

        assert isinstance(result["plan"], list)
        assert len(result["plan"]) == 3
        assert result["plan"][0] == "Parse input string"
        assert result["status"] == "planning_complete"
        assert any(t["agent"] == "planner" for t in result["thought_trace"])

    @patch("agents.planner_agent.ChatOpenAI")
    @patch("agents.planner_agent.search_memory", return_value=[])
    def test_planner_records_thought_trace(self, mock_memory, mock_llm_cls):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response("1. Step one\n2. Step two")
        mock_llm_cls.return_value = mock_llm

        from agents.planner_agent import run_planner

        state = _base_state()
        result = run_planner(state)

        trace = result["thought_trace"]
        assert len(trace) >= 1
        planner_entries = [t for t in trace if t["agent"] == "planner"]
        assert planner_entries, "Expected at least one planner thought trace entry"

    @patch("agents.planner_agent.ChatOpenAI")
    @patch("agents.planner_agent.search_memory", return_value=[])
    def test_planner_handles_llm_error_gracefully(self, mock_memory, mock_llm_cls):
        mock_llm = MagicMock()
        mock_llm.invoke.side_effect = RuntimeError("LLM unavailable")
        mock_llm_cls.return_value = mock_llm

        from agents.planner_agent import run_planner

        state = _base_state()
        result = run_planner(state)

        # Should still produce a plan (fallback)
        assert isinstance(result["plan"], list)
        assert len(result["plan"]) >= 1
        assert len(result["errors"]) == 1


# ---------------------------------------------------------------------------
# Coder Agent
# ---------------------------------------------------------------------------


class TestCoderAgent:
    @patch("agents.coder_agent.ChatOpenAI")
    @patch("agents.coder_agent.execute_code")
    def test_coder_produces_code_on_success(self, mock_execute, mock_llm_cls):
        code_output = 'def reverse_string(s: str) -> str:\n    return s[::-1]'
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response(code_output)
        mock_llm_cls.return_value = mock_llm

        mock_execute.invoke.return_value = {
            "stdout": "",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
            "blocked": False,
            "block_reason": "",
        }

        from agents.coder_agent import run_coder

        state = _base_state(
            plan=["Implement reverse_string function"],
            research="Use Python slice notation s[::-1]",
        )
        result = run_coder(state)

        assert "reverse_string" in result["code"]
        assert result["status"] == "coding_complete"

    @patch("agents.coder_agent.ChatOpenAI")
    @patch("agents.coder_agent.execute_code")
    def test_coder_self_corrects_on_failure(self, mock_execute, mock_llm_cls):
        failing_code = "def bad(): raise ValueError('oops')"
        fixed_code = "def reverse_string(s): return s[::-1]"

        mock_llm = MagicMock()
        mock_llm.invoke.side_effect = [
            _mock_llm_response(failing_code),  # initial generation
            _mock_llm_response(fixed_code),    # correction attempt 1
        ]
        mock_llm_cls.return_value = mock_llm

        mock_execute.invoke.side_effect = [
            {
                "stdout": "",
                "stderr": "ValueError: oops",
                "exit_code": 1,
                "timed_out": False,
                "blocked": False,
                "block_reason": "",
            },
            {
                "stdout": "",
                "stderr": "",
                "exit_code": 0,
                "timed_out": False,
                "blocked": False,
                "block_reason": "",
            },
        ]

        from agents.coder_agent import run_coder

        state = _base_state(
            plan=["Implement function"],
            research="Use slicing",
        )
        result = run_coder(state)

        # Verify correction happened (LLM was called twice)
        assert mock_llm.invoke.call_count == 2
        # At least one correction trace entry
        correction_entries = [
            t for t in result["thought_trace"]
            if "Self-correction" in t.get("thought", "")
        ]
        assert len(correction_entries) >= 1

    @patch("agents.coder_agent.ChatOpenAI")
    @patch("agents.coder_agent.execute_code")
    def test_coder_stops_at_max_corrections(self, mock_execute, mock_llm_cls):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response("def broken(): pass")
        mock_llm_cls.return_value = mock_llm

        # Always fail
        mock_execute.invoke.return_value = {
            "stdout": "",
            "stderr": "error",
            "exit_code": 1,
            "timed_out": False,
            "blocked": False,
            "block_reason": "",
        }

        with patch("agents.coder_agent.get_settings") as mock_cfg:
            settings = MagicMock()
            settings.self_correction_loops = 2
            settings.openai_api_key = "test"
            settings.openai_model = "gpt-4o"
            settings.temperature = 0.1
            settings.max_tokens_per_agent = 4000
            mock_cfg.return_value = settings

            from agents.coder_agent import run_coder  # re-import after patch

            state = _base_state(plan=["step"], research="info")
            result = run_coder(state)

        assert result["status"] == "coding_complete"
        assert len(result["errors"]) > 0


# ---------------------------------------------------------------------------
# Reviewer Agent
# ---------------------------------------------------------------------------


class TestReviewerAgent:
    @patch("agents.reviewer_agent.ChatOpenAI")
    @patch("agents.reviewer_agent.add_memory")
    def test_reviewer_returns_approved(self, mock_faiss, mock_llm_cls):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response(
            "VERDICT: APPROVED\nSUMMARY: Code is correct and clean."
        )
        mock_llm_cls.return_value = mock_llm

        from agents.reviewer_agent import run_reviewer

        state = _base_state(
            plan=["Implement function"],
            code="def reverse_string(s): return s[::-1]",
        )
        result = run_reviewer(state)

        assert result["status"] == "approved"
        assert "APPROVED" in result["review"]
        assert result["final_output"] != ""
        mock_faiss.assert_called_once()

    @patch("agents.reviewer_agent.ChatOpenAI")
    @patch("agents.reviewer_agent.add_memory")
    def test_reviewer_returns_needs_revision(self, mock_faiss, mock_llm_cls):
        mock_llm = MagicMock()
        mock_llm.invoke.return_value = _mock_llm_response(
            "VERDICT: NEEDS_REVISION\nISSUES:\n- Missing type hints\nSUMMARY: Needs improvement."
        )
        mock_llm_cls.return_value = mock_llm

        from agents.reviewer_agent import run_reviewer

        state = _base_state(
            plan=["Implement function"],
            code="def reverse_string(s): return s[::-1]",
        )
        result = run_reviewer(state)

        assert result["status"] == "needs_revision"
        assert "NEEDS_REVISION" in result["review"]
        mock_faiss.assert_not_called()
