"""The Change Impact Agent's *plan* is autonomous; its *writes* are not (D-045).

Contract: ``specs/autonomous-change-impact-agent.md`` — "Autonomous in deciding
what to investigate next; never in approving or publishing anything" — plus
AGENTS.md policy 7. These tests pin both halves:

* a plan may skip reads and still produce an evidence-cited report;
* a plan may not name the report write, redirect the investigation to another
  document, or approve/verify/publish anything;
* a failed plan falls back to the reproducible rule policy instead of aborting.
"""

from __future__ import annotations

from backend.app.agent.planner import (
    READ_TOOLS,
    InvestigationState,
    ModelPlanner,
    RulePlanner,
    validate_step,
)
from tests.change_helpers import (
    TOOL_NAMES,
    build_version_change,
    change_event_row,
)
from tests.change_helpers import run_investigation as run_agent
from tests.extraction_helpers import make_client


def _state() -> InvestigationState:
    return InvestigationState(
        document_id=4, product_id=1, old_version_id=7, new_version_id=9
    )


def test_the_rule_planner_reads_both_sides_then_stops():
    state = _state()
    planner = RulePlanner()

    assert planner.choose(state)["tool"] == "get_document_versions"
    state.done.append("get_document_versions")
    assert planner.choose(state)["tool"] == "search_claims"
    state.done.append("search_claims")

    # Nothing read yet on either side: there is nothing to inspect, and nothing
    # is invented to fill the gap.
    assert planner.choose(state) is None

    state.old_claims = [{"id": 1, "evidence_ids": []}]
    state.new_claims = [{"id": 2, "evidence_ids": [11]}]
    third = planner.choose(state)
    assert third["tool"] == "retrieve_evidence"
    assert third["input"]["evidence_ids"] == [11]

    state.done.append("retrieve_evidence")
    assert planner.choose(state) is None


def test_the_report_write_is_not_a_planner_choice():
    state = _state()
    assert "generate_impact_report" not in READ_TOOLS
    assert READ_TOOLS < TOOL_NAMES, "the planner sees the read tools, not the write"

    for payload in (
        {"decision": "tool", "tool": "generate_impact_report", "input": {}},
        {"decision": "tool", "tool": "approve_claim", "input": {}},
        {"decision": "tool"},
    ):
        try:
            validate_step(payload, state)
        except (ValueError, KeyError, TypeError):
            continue
        raise AssertionError(f"planner accepted a non-read decision: {payload!r}")


def test_a_failed_plan_falls_back_to_the_rule_policy():
    """Transport and schema failures degrade; they never end an investigation."""
    import httpx

    def transport_down(_summary):
        raise httpx.ConnectError("no route to the provider")

    def off_schema(_summary):
        raise ValueError("planner payload did not match the schema")

    for ask in (transport_down, off_schema):
        step = ModelPlanner(ask).choose(_state())
        assert step["tool"] == "get_document_versions", (
            "a planner failure degrades to the reproducible policy, never to a guess"
        )


def test_a_model_plan_may_not_redirect_the_investigation():
    def wrong_document(_summary):
        return {
            "decision": "tool",
            "tool": "get_document_versions",
            "input": {"document_id": 999},
        }

    step = ModelPlanner(wrong_document).choose(_state())
    assert step["input"]["document_id"] == 4, (
        "the event's document is a fact of the investigation, not a model choice"
    )


class _ScriptedPlanner:
    """Stands in for a model: a fixed list of steps, recording what it observed."""

    name = "scripted"

    def __init__(self, steps):
        self._steps = list(steps)
        self.seen = []

    def choose(self, state):
        self.seen.append(state.summary())
        return self._steps.pop(0) if self._steps else None


def test_an_agentic_plan_can_skip_a_read_and_still_produce_a_valid_report(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        planner = _ScriptedPlanner(
            [
                {"tool": "get_document_versions", "input": {}},
                {"tool": "search_claims", "input": {}},
            ]
        )

        run = run_agent(
            client, scenario["change_event_id"], iteration_budget=4, planner=planner
        )

        assert int(run["iterations_used"]) == 3, run  # two reads + the report write
        assert run["outcome"] == "report_ready"
        assert [entry["tool"] for entry in run["trace"]] == [
            "get_document_versions",
            "search_claims",
            "generate_impact_report",
        ]
        assert run["trace"][-1]["planner"] == "scripted"
        assert planner.seen[0]["tools_already_used"] == []
        assert planner.seen[1]["tools_already_used"] == ["get_document_versions"]

        event = change_event_row(scenario["change_event_id"])
        assert event["impact_report"]["changed_values"], (
            "finishing early still yields evidence-cited changes, built from what "
            "was actually read"
        )


def test_a_bad_tool_call_is_recorded_without_aborting_the_run(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        planner = _ScriptedPlanner(
            [
                {
                    "tool": "compare_claims",
                    "input": {"claim_id_a": 10**9, "claim_id_b": 10**9},
                },
                {"tool": "get_document_versions", "input": {}},
                {"tool": "search_claims", "input": {}},
            ]
        )

        run = run_agent(
            client, scenario["change_event_id"], iteration_budget=4, planner=planner
        )

        first = run["trace"][0]
        assert first["tool"] == "compare_claims"
        assert "error" in first["output"], first
        assert run["outcome"] == "report_ready", (
            "one bad step is observed and recorded; it does not end the investigation"
        )
