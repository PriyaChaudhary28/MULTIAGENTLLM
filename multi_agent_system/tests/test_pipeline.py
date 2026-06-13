"""
tests/test_pipeline.py
Integration tests for the LangGraph pipeline.
All 4 agents are mocked — tests verify graph topology, routing, and loop behaviour.
No real credentials required.
"""

import asyncio
from unittest.mock import MagicMock, patch

import pytest

from graph.state import AgentState


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _base_state(**overrides) -> AgentState:
    state = AgentState(
        task="Build a REST API",
        plan=[],
        research="",
        code="",
        review="",
        final_output="",
        iteration=0,
        errors=[],
        thought_trace=[],
        session_id="pipeline-test-001",
        tool_calls=[],
        status="pending",
    )
    state.update(overrides)
    return state


def _make_planner_side_effect():
    def _planner(state):
        state["plan"] = ["Define routes", "Implement handlers", "Add tests"]
        state["status"] = "planning_complete"
        state["thought_trace"].append({"agent": "planner", "thought": "planned"})
        return state
    return _planner


def _make_researcher_side_effect():
    def _researcher(state):
        state["research"] = "FastAPI is ideal for REST APIs."
        state["status"] = "research_complete"
        state["thought_trace"].append({"agent": "researcher", "thought": "researched"})
        return state
    return _researcher


def _make_coder_side_effect(code: str = "def api(): pass"):
    def _coder(state):
        state["code"] = code
        state["status"] = "coding_complete"
        state["thought_trace"].append({"agent": "coder", "thought": "coded"})
        return state
    return _coder


def _make_reviewer_side_effect(verdict: str = "approved"):
    def _reviewer(state):
        state["iteration"] = state.get("iteration", 0) + 1
        if verdict == "approved":
            state["status"] = "approved"
            state["review"] = "VERDICT: APPROVED\nSUMMARY: Looks good."
            state["final_output"] = "# Done\n```python\ndef api(): pass\n```"
        else:
            state["status"] = "needs_revision"
            state["review"] = "VERDICT: NEEDS_REVISION\nISSUES:\n- Missing error handling"
        state["thought_trace"].append({"agent": "reviewer", "thought": "reviewed"})
        return state
    return _reviewer


# ---------------------------------------------------------------------------
# Graph execution order
# ---------------------------------------------------------------------------


class TestPipelineOrder:
    @patch("graph.pipeline.reviewer_node")
    @patch("graph.pipeline.coder_node")
    @patch("graph.pipeline.researcher_node")
    @patch("graph.pipeline.planner_node")
    def test_executes_in_correct_order(
        self, mock_planner, mock_researcher, mock_coder, mock_reviewer
    ):
        """Agents must run in order: planner → researcher → coder → reviewer."""
        call_order = []

        def track(name, fn):
            def _wrapper(state):
                call_order.append(name)
                return fn(state)
            return _wrapper

        mock_planner.side_effect = track("planner", _make_planner_side_effect())
        mock_researcher.side_effect = track("researcher", _make_researcher_side_effect())
        mock_coder.side_effect = track("coder", _make_coder_side_effect())
        mock_reviewer.side_effect = track("reviewer", _make_reviewer_side_effect("approved"))

        # Rebuild graph with mocked nodes
        from graph.pipeline import build_graph

        graph = build_graph()
        state = _base_state()
        graph.invoke(state)

        assert call_order == ["planner", "researcher", "coder", "reviewer"]

    @patch("graph.pipeline.reviewer_node")
    @patch("graph.pipeline.coder_node")
    @patch("graph.pipeline.researcher_node")
    @patch("graph.pipeline.planner_node")
    def test_loops_back_on_needs_revision(
        self, mock_planner, mock_researcher, mock_coder, mock_reviewer
    ):
        """When reviewer returns NEEDS_REVISION, coder must be called again."""
        coder_call_count = [0]
        reviewer_call_count = [0]

        def counting_coder(state):
            coder_call_count[0] += 1
            return _make_coder_side_effect()(state)

        def alternating_reviewer(state):
            reviewer_call_count[0] += 1
            # Fail on first call, approve on second
            if reviewer_call_count[0] == 1:
                return _make_reviewer_side_effect("needs_revision")(state)
            return _make_reviewer_side_effect("approved")(state)

        mock_planner.side_effect = _make_planner_side_effect()
        mock_researcher.side_effect = _make_researcher_side_effect()
        mock_coder.side_effect = counting_coder
        mock_reviewer.side_effect = alternating_reviewer

        from graph.pipeline import build_graph

        graph = build_graph()
        state = _base_state()
        final = graph.invoke(state)

        assert coder_call_count[0] == 2, "Coder should be called twice (1 initial + 1 retry)"
        assert reviewer_call_count[0] == 2
        assert final["status"] == "approved"

    @patch("graph.pipeline.reviewer_node")
    @patch("graph.pipeline.coder_node")
    @patch("graph.pipeline.researcher_node")
    @patch("graph.pipeline.planner_node")
    def test_stops_at_max_iterations(
        self, mock_planner, mock_researcher, mock_coder, mock_reviewer
    ):
        """Pipeline must stop looping once MAX_ITERATIONS is reached."""
        mock_planner.side_effect = _make_planner_side_effect()
        mock_researcher.side_effect = _make_researcher_side_effect()
        mock_coder.side_effect = _make_coder_side_effect()
        mock_reviewer.side_effect = _make_reviewer_side_effect("needs_revision")

        with patch("graph.pipeline.get_settings") as mock_cfg:
            settings = MagicMock()
            settings.max_iterations = 3
            mock_cfg.return_value = settings

            from graph.pipeline import build_graph

            graph = build_graph()
            state = _base_state()
            final = graph.invoke(state)

        # Should not loop forever
        assert final["iteration"] <= 3 + 1  # +1 because reviewer increments after checking


# ---------------------------------------------------------------------------
# run_pipeline async wrapper
# ---------------------------------------------------------------------------


class TestRunPipeline:
    @pytest.mark.asyncio
    @patch("graph.pipeline._compiled_graph")
    async def test_run_pipeline_returns_agent_state(self, mock_graph):
        from graph.pipeline import run_pipeline

        expected = _base_state(status="approved", final_output="# Done", iteration=1)
        mock_graph.invoke.return_value = expected

        result = await run_pipeline(task="Build a REST API")

        assert result["status"] == "approved"
        assert result["final_output"] == "# Done"
        assert "session_id" in result

    @pytest.mark.asyncio
    @patch("graph.pipeline._compiled_graph")
    async def test_run_pipeline_generates_session_id(self, mock_graph):
        from graph.pipeline import run_pipeline

        mock_graph.invoke.return_value = _base_state(status="approved")

        result1 = await run_pipeline(task="Task A")
        result2 = await run_pipeline(task="Task B")

        assert result1["session_id"] != result2["session_id"]

    @pytest.mark.asyncio
    @patch("graph.pipeline._compiled_graph")
    async def test_run_pipeline_handles_exception(self, mock_graph):
        from graph.pipeline import run_pipeline

        mock_graph.invoke.side_effect = RuntimeError("Graph crashed")

        result = await run_pipeline(task="Failing task")

        assert result["status"] == "failed"
        assert len(result["errors"]) > 0
