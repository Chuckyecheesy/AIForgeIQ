"""Phase 5 red baseline — the evidence-cited impact report (AT-008 … AT-011).

Contract (``specs/autonomous-change-impact-agent.md`` §Impact report schema):

* AT-008 — the agent identifies the changed value (35 % → 20 %) and states both
  sides of the change.
* AT-009 — it finds the dependent claim: the v1 claim a human approved against
  the document version the revision supersedes.
* AT-010 — every material finding cites evidence ids that resolve to rows in
  ``evidence``, from *both* versions, with locators; the report is persisted to
  ``change_events.impact_report`` and the run to ``agent_runs.trace``.
* AT-011 — applicability stays explicitly uncertain: supplier data is not the
  finished-product composition, so the report raises an unresolved question and
  recommends review instead of asserting a product-level value.
* A report citing nonexistent ids, missing required keys, an unknown outcome or a
  budget-exhausted outcome without unresolved questions is rejected by
  ``generate_impact_report`` (validation lives behind that tool).
* The loop is bounded to six iterations (V0 budget).
"""

from __future__ import annotations

import pytest

from tests.change_helpers import (
    FLIP_ACTION,
    MAX_ITERATIONS,
    TOOL_NAMES,
    agent_run_row,
    apply_impact_report,
    build_version_change,
    change_event_row,
    evidence_row,
    open_tools,
    run_investigation,
    sample_report,
)
from tests.extraction_helpers import make_client
from tests.review_helpers import claim_row


def _report(client, isolated_env) -> tuple[dict, dict]:
    scenario = build_version_change(client, isolated_env / "fixtures")
    run_investigation(client, scenario["change_event_id"])
    event = change_event_row(scenario["change_event_id"])
    report = event["impact_report"]
    assert isinstance(report, dict), "the agent must persist a structured report: %r" % (report,)
    scenario["run"] = agent_run_row(scenario["change_event_id"])
    return scenario, report


def test_at008_agent_identifies_change(isolated_env):
    with make_client() as client:
        scenario, report = _report(client, isolated_env)

        changed = [
            entry for entry in report["changed_values"] if entry["field_key"] == "recycled_content"
        ]
        assert len(changed) == 1, (
            "exactly one recycled_content change (35 %% -> 20 %%) must be reported; got %r"
            % (report["changed_values"],)
        )
        entry = changed[0]
        assert "35" in str(entry["old"]), entry
        assert "20" in str(entry["new"]), entry
        assert scenario["claim_id"] and scenario["v2_claim_id"]


def test_at009_dependent_claim_found(isolated_env):
    with make_client() as client:
        scenario, report = _report(client, isolated_env)

        affected = {int(item["claim_id"]): item for item in report["affected_claims"]}
        assert scenario["claim_id"] in affected, (
            "the verified v1 claim is the dependent claim; report names %r" % (sorted(affected),)
        )
        entry = affected[scenario["claim_id"]]
        assert entry["field_key"] == "recycled_content"
        assert entry["severity"] in {"high", "medium", "low"}, entry
        assert str(entry["reason"]).strip(), "an affected claim needs a stated reason"
        assert entry["evidence_ids"], "an affected claim must cite evidence"


def test_at010_impact_report_cites_evidence_ids(isolated_env):
    with make_client() as client:
        scenario, report = _report(client, isolated_env)

        changed = [
            entry for entry in report["changed_values"] if entry["field_key"] == "recycled_content"
        ][0]
        cited = {int(evidence_id) for evidence_id in changed["evidence_ids"]}
        assert len(cited) >= 2, "the change must cite the old and the new evidence chain"

        versions = {int(evidence_row(evidence_id)["document_version_id"]) for evidence_id in cited}
        assert versions == {scenario["v1_version_id"], scenario["v2_version_id"]}, (
            "AT-010 needs one citation from v1 and one from v2; got %r" % (versions,)
        )
        for evidence_id in cited:
            locator = evidence_row(evidence_id)["locator"]
            assert isinstance(locator, dict) and locator, (
                "evidence %d has no source location" % evidence_id
            )

        for entry in report["affected_claims"] + report["applicability_findings"]:
            assert entry.get("evidence_ids"), "every finding cites evidence ids: %r" % (entry,)
            for evidence_id in entry["evidence_ids"]:
                evidence_row(int(evidence_id))  # raises if the id does not resolve

        stored = change_event_row(scenario["change_event_id"])["impact_report"]
        assert int(stored["change_event_id"]) == scenario["change_event_id"]
        assert stored["changed_values"] == report["changed_values"]

        trace = scenario["run"]["trace"]
        assert isinstance(trace, list) and trace, "the investigation trace must be persisted"


def test_at011_applicability_uncertainty(isolated_env):
    with make_client() as client:
        scenario, report = _report(client, isolated_env)

        unresolved = [
            finding
            for finding in report["applicability_findings"]
            if finding.get("status") == "unresolved"
        ]
        assert unresolved, (
            "supplier-typical data must not be asserted as the finished-product "
            "composition; findings: %r" % (report["applicability_findings"],)
        )

        text = " ".join(str(finding.get("question") or "") for finding in unresolved).lower()
        assert any(
            word in text
            for word in ("product", "composition", "lot", "supplier", "typical", "scope")
        ), "the applicability question must be about supplier-vs-product scope; got %r" % (text,)

        assert report["unresolved_questions"], (
            "unresolved questions are explicit; the agent never guesses"
        )

        actions = [action for action in report["recommended_actions"] if action["action"] == FLIP_ACTION]
        assert actions, "recommended_actions must recommend review: %r" % (
            report["recommended_actions"],
        )
        targets = {int(target) for action in actions for target in action["targets"]}
        assert scenario["claim_id"] in targets

        for entry in report["changed_values"]:
            assert entry.get("evidence_ids"), (
                "no material change may be stated without evidence: %r" % (entry,)
            )


def test_generate_impact_report_rejects_unresolvable_ids(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        assert scenario["claim_id"]

        def _attempt(payload: dict, label: str) -> None:
            tools, session = open_tools(client)
            try:
                with pytest.raises(ValueError):
                    tools.generate_impact_report(payload)
            finally:
                session.close()
            assert change_event_row(scenario["change_event_id"])["impact_report"] is None, (
                "a rejected report must not be persisted (%s)" % label
            )

        bad_evidence = sample_report(scenario)
        bad_evidence["changed_values"][0]["evidence_ids"] = [10**9]
        _attempt(bad_evidence, "nonexistent evidence id")

        bad_claim = sample_report(scenario)
        bad_claim["affected_claims"][0]["claim_id"] = 10**9
        _attempt(bad_claim, "nonexistent claim id")


def test_generate_impact_report_rejects_malformed_or_guessing_reports(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")

        def _attempt(payload: dict, label: str) -> None:
            tools, session = open_tools(client)
            try:
                with pytest.raises(ValueError):
                    tools.generate_impact_report(payload)
            finally:
                session.close()
            assert change_event_row(scenario["change_event_id"])["impact_report"] is None, (
                "a rejected report must not be persisted (%s)" % label
            )

        missing_key = sample_report(scenario)
        missing_key.pop("unresolved_questions")
        _attempt(missing_key, "missing unresolved_questions")

        unknown_outcome = sample_report(scenario)
        unknown_outcome["outcome"] = "confident_guess"
        _attempt(unknown_outcome, "unknown outcome")

        guessing_budget = sample_report(scenario)
        guessing_budget["outcome"] = "budget_exhausted"
        guessing_budget["unresolved_questions"] = []
        _attempt(guessing_budget, "budget exhausted without unresolved questions")


def test_agent_run_trace_is_bounded_to_six_iterations(isolated_env):
    from backend.app.agent import graph as agent_graph

    assert agent_graph.MAX_ITERATIONS == MAX_ITERATIONS

    with make_client() as client:
        scenario, _ = _report(client, isolated_env)
        run = scenario["run"]

        iterations = int(run["iterations_used"])
        assert 1 <= iterations <= MAX_ITERATIONS, run
        assert run["outcome"] in {"report_ready", "budget_exhausted"}, run
        assert run["finished_at"] is not None

        trace = run["trace"]
        assert len(trace) == iterations, (
            "one trace entry per investigation iteration; %d entries for %d iterations"
            % (len(trace), iterations)
        )
        for entry in trace:
            assert isinstance(entry, dict) and {"tool", "input"} <= set(entry), entry
            assert entry["tool"] in TOOL_NAMES, entry

        assert run["llm_profile"], "the run records the LLM profile in effect"
        assert run["jev_profile"], "the run records the Jev profile in effect"

        report = change_event_row(scenario["change_event_id"])["impact_report"]
        assert int(report["iterations_used"]) == iterations
        assert report["outcome"] == run["outcome"]


def test_budget_exhaustion_reports_open_questions_without_guessing(isolated_env):
    """The budget is real: a spent budget stops reading and never guesses.

    With a single iteration the loop can afford no reads at all, so it must emit
    ``budget_exhausted`` with explicit unresolved questions, keep the verified claim
    untouched and recommend nothing. (D-006/D-012 authorise cutting the budget from
    6 to 2 under time pressure, so this path has to work, not just exist.)
    """
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        run = run_investigation(client, scenario["change_event_id"], iteration_budget=1)

        assert run["outcome"] == "budget_exhausted", run
        assert int(run["iterations_used"]) == 1, run
        assert len(run["trace"]) == 1, run["trace"]
        assert run["trace"][0]["tool"] == "generate_impact_report"

        event = change_event_row(scenario["change_event_id"])
        report = event["impact_report"]
        assert isinstance(report, dict), "the exhausted report must still be persisted"
        assert report["outcome"] == "budget_exhausted"
        assert int(report["iterations_used"]) == 1
        assert report["unresolved_questions"], "an exhausted budget states its questions"
        assert report["changed_values"] == []
        assert report["affected_claims"] == []
        assert report["recommended_actions"] == []
        assert event["status"] == "report_ready"

        # A spent budget is not a licence to guess: nothing is affected, nothing flips.
        assert claim_row(scenario["claim_id"])["status"] == "verified"
        assert apply_impact_report(client, scenario["change_event_id"]) == []
