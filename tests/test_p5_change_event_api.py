"""The two human-triggered change-event HTTP actions (D-044).

Contract: ``specs/api-specification.md`` (``POST /api/change-events/{id}/investigate``
and ``…/apply``) and ``specs/autonomous-change-impact-agent.md`` §Trigger & lifecycle.

Before D-044 both steps were Python-only, so a ``pending_confirmation`` event could
never advance from the operator surface: the demo was driven from a heredoc. These
tests pin the *transport* — the agent/flip logic itself is
``test_p5_needs_review_flip.py`` and ``test_p5_impact_report.py``.
"""

from __future__ import annotations

from tests.change_helpers import build_version_change, change_event_row
from tests.extraction_helpers import make_client
from tests.review_helpers import approve, claim_row


def test_investigate_endpoint_runs_the_agent_and_persists_the_report(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")

        response = client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["change_event_id"] == scenario["change_event_id"]
        assert body["status"] == "report_ready"
        assert body["agent_run"]["outcome"] == "report_ready"
        assert 1 <= body["agent_run"]["iterations_used"] <= 6, body

        event = change_event_row(scenario["change_event_id"])
        assert event["status"] == "report_ready"
        assert event["impact_report"] is not None
        assert claim_row(scenario["claim_id"])["status"] == "verified", (
            "the agent recommends; it never mutates a claim"
        )


def test_investigated_event_serves_its_trace_and_report_to_the_screen(isolated_env):
    """What ``/change`` renders: agent_run.iterations and the report sections."""
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")

        listed = client.get("/api/change-events").json()["change_events"]
        event = next(item for item in listed if item["id"] == scenario["change_event_id"])
        assert event["agent_run"] is not None
        assert event["agent_run"]["iterations"], "the trace is what the trace view renders"
        assert event["impact_report"]["changed_values"], event["impact_report"]
        assert event["impact_report"]["unresolved_questions"], (
            "a report never claims certainty it does not have"
        )


def test_investigate_endpoint_refuses_a_second_run(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        first = client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")
        assert first.status_code == 200, first.text

        again = client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")
        assert again.status_code == 409, again.text
        assert "report_ready" in again.json()["detail"]


def test_investigate_endpoint_404s_for_an_unknown_event(isolated_env):
    with make_client() as client:
        response = client.post("/api/change-events/999999/investigate")
        assert response.status_code == 404, response.text


def test_apply_endpoint_flips_verified_claims_and_is_idempotent(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")

        applied = client.post(f"/api/change-events/{scenario['change_event_id']}/apply")
        assert applied.status_code == 200, applied.text
        body = applied.json()
        assert scenario["claim_id"] in body["flipped_claim_ids"], body
        assert claim_row(scenario["claim_id"])["status"] == "needs_review"
        assert body["affected_claim_ids"] == sorted(body["flipped_claim_ids"]), body

        again = client.post(f"/api/change-events/{scenario['change_event_id']}/apply")
        assert again.status_code == 200, again.text
        assert again.json()["flipped_claim_ids"] == [], "re-applying is a no-op"


def test_apply_endpoint_refuses_before_a_report_exists(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        response = client.post(f"/api/change-events/{scenario['change_event_id']}/apply")
        assert response.status_code == 409, response.text
        assert "no impact report" in response.json()["detail"]
        assert claim_row(scenario["claim_id"])["status"] == "verified", (
            "a refused apply changes nothing"
        )


def test_flipped_claim_says_which_change_event_moved_it(isolated_env):
    """The claim itself names the revision that invalidated it (D-045)."""
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        url = f"/api/products/{scenario['product_id']}/claims"

        before = next(
            item
            for item in client.get(url).json()["claims"]
            if item["id"] == scenario["claim_id"]
        )
        assert before["flagged_by_change_event"] is None, "nothing has moved it yet"

        client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")
        client.post(f"/api/change-events/{scenario['change_event_id']}/apply")

        claims = client.get(url).json()["claims"]
        flagged = next(item for item in claims if item["id"] == scenario["claim_id"])
        assert flagged["status"] == "needs_review"
        flag = flagged["flagged_by_change_event"]
        assert flag["change_event_id"] == scenario["change_event_id"]
        assert (flag["from_status"], flag["to_status"]) == ("verified", "needs_review")
        assert flag["at"], "the flip is stamped"

        untouched = next(item for item in claims if item["id"] == scenario["v2_claim_id"])
        assert untouched["flagged_by_change_event"] is None, (
            "an unaffected claim must not borrow another claim's provenance"
        )


def test_the_flag_clears_once_the_operator_redecides(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        client.post(f"/api/change-events/{scenario['change_event_id']}/investigate")
        client.post(f"/api/change-events/{scenario['change_event_id']}/apply")
        approve(client, scenario["claim_id"])

        claims = client.get(f"/api/products/{scenario['product_id']}/claims").json()["claims"]
        claim = next(item for item in claims if item["id"] == scenario["claim_id"])
        assert claim["status"] == "verified"
        assert claim["flagged_by_change_event"] is None, (
            "the newest transition is the human decision, not the flip"
        )
