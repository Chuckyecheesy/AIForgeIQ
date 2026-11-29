"""The Change Impact loop is a LangGraph ``StateGraph`` (D-100).

Behaviour — plan-chosen reads, the bounded budget, the trace, the final report
write — is pinned by ``test_p5_agentic_planner.py`` and the durability suite.
This file pins the structure that replaced the hand-written ``while``: the graph
is compiled from ``plan``/``act``/``report``, the loop edge goes back to ``plan``,
and the budget's exit is a conditional edge straight to ``report`` — so the only
write stays a node rather than a planner choice (AGENTS.md policy 7, AT-016).
"""

from __future__ import annotations

from backend.app.agent.graph import build_graph
from backend.app.agent.planner import RulePlanner


def _graph():
    # Nodes are not invoked here, so the collaborators can be inert: this is a
    # structural assertion about the compiled topology.
    return build_graph(
        event=None,
        tools=None,
        run=None,
        session=None,
        planner=RulePlanner(),
        budget=6,
        reads_affordable=5,
    )


def test_the_investigation_is_a_compiled_langgraph():
    graph = _graph()
    assert type(graph).__name__ == "CompiledStateGraph"
    assert {"plan", "act", "report"} <= set(graph.get_graph().nodes)


def test_the_budget_routes_straight_to_the_report_write():
    edges = {(edge.source, edge.target) for edge in _graph().get_graph().edges}
    assert ("plan", "act") in edges, "an affordable read is performed"
    assert ("act", "plan") in edges, "each read returns to planning"
    assert ("plan", "report") in edges, (
        "the exhausted budget (or a finished plan) goes to the write"
    )
