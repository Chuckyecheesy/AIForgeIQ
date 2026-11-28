"""Phase 5 red baseline — deterministic needs_review flip and AT-012.

Contract (``specs/autonomous-change-impact-agent.md`` §Trigger & lifecycle step 4,
``specs/claim-lifecycle.md`` §Change events, ``specs/database-schema.md`` invariant 3):

* The agent only recommends. A deterministic service
  (``backend/app/change_impact.py``, outside the agent package) applies the
  report: affected ``verified`` claims move to ``needs_review``, recorded
  append-only in ``claim_status_history`` with the ``change_event_id`` stamped.
* Applying is idempotent and never touches ``rejected`` or active claims; it
  never verifies anything.
* AT-012 — a claim under review leaves the public projection: the internal
  preview shows it in ``pending.would_leave`` immediately, the already-published
  snapshot is immutable, and the next (still gated) publish omits the field while
  keeping ``public_id`` stable.
* The change event starts ``pending_confirmation`` → ``report_ready`` and becomes
  ``resolved`` once the operator re-decides the affected claims.
"""

from __future__ import annotations

import json

from tests.change_helpers import (
    apply_impact_report,
    build_version_change,
    change_event_row,
    run_investigation,
)
from tests.extraction_helpers import make_client
from tests.review_helpers import (
    approve,
    claim_row,
    edit,
    manual_claim,
    passport_rows,
    publish,
    reject,
    status_history,
)


def _publishable_baseline(client, product_id: int) -> dict[str, int]:
    """Every block gets a verified claim; ``carbon_footprint_per_kg`` is unrelated
    to the declaration revision, so the Sustainability block stays publishable once
    the recycled-content claim is under review."""
    ids: dict[str, int] = {}
    for field_key, value in (
        ("product_name", "TIG-welded aluminium sensor bracket"),
        ("net_mass_kg", "1.42"),
        ("country_of_manufacture", "Canada"),
        ("carbon_footprint_per_kg", "2.4"),
    ):
        claim = manual_claim(client, product_id, field_key, value, scope="product_level")
        approve(client, claim["id"])
        ids[field_key] = claim["id"]
    return ids


def test_at012_public_projection_drops_needs_review(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        product_id = scenario["product_id"]
        baseline = _publishable_baseline(client, product_id)

        first = publish(client, product_id)
        assert first.status_code == 201, first.text
        public_id = first.json()["public_id"]
        assert "recycled_content" in first.json()["payload"]["blocks"]["sustainability"]["fields"]

        published = client.get(f"/api/passport/{public_id}")
        assert published.status_code == 200, published.text
        assert "recycled_content" in published.json()["blocks"]["sustainability"]["fields"]

        run_investigation(client, scenario["change_event_id"])
        flipped = apply_impact_report(client, scenario["change_event_id"])

        assert scenario["claim_id"] in flipped, (
            "the deterministic service must flip the dependent verified claim; flipped %r"
            % (flipped,)
        )
        assert claim_row(scenario["claim_id"])["status"] == "needs_review"
        assert claim_row(baseline["carbon_footprint_per_kg"])["status"] == "verified", (
            "a claim outside the change event keeps its decision"
        )

        preview = client.get(f"/api/products/{product_id}/passport")
        assert preview.status_code == 200, preview.text
        pending = preview.json()["pending"]
        assert "recycled_content" in pending["would_leave"], pending

        still_published = client.get(f"/api/passport/{public_id}")
        assert "recycled_content" in still_published.json()["blocks"]["sustainability"]["fields"], (
            "a published snapshot is immutable; the field leaves only at the next publish"
        )

        second = publish(client, product_id)
        assert second.status_code == 201, second.text
        assert second.json()["public_id"] == public_id, "public_id is stable across versions"
        assert second.json()["version_no"] == 2

        latest = client.get(f"/api/passport/{public_id}").json()
        sustainability = latest["blocks"]["sustainability"]
        assert "recycled_content" not in sustainability["fields"], sustainability
        assert any("recycled_content" in item for item in latest["gap_disclosures"]), latest[
            "gap_disclosures"
        ]
        assert "20" not in json.dumps(sustainability), (
            "the unverified revision value must never reach the public passport"
        )
        assert len(passport_rows(product_id)) == 2


def test_flip_is_append_only_and_only_touches_verified_claims(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        rejected = manual_claim(
            client, scenario["product_id"], "carbon_footprint_per_kg", "9.9", scope="product_level"
        )
        reject(client, rejected["id"], "unsourced operator value")

        history_before = len(status_history(scenario["claim_id"]))
        run_investigation(client, scenario["change_event_id"])
        flipped = apply_impact_report(client, scenario["change_event_id"])

        assert flipped == sorted(set(flipped)), flipped
        assert scenario["claim_id"] in flipped
        assert claim_row(scenario["claim_id"])["status"] == "needs_review"
        assert claim_row(rejected["id"])["status"] == "rejected", (
            "the deterministic flip only moves verified claims"
        )
        assert claim_row(scenario["v2_claim_id"])["status"] in {"extracted", "needs_review"}

        history = status_history(scenario["claim_id"])
        assert len(history) == history_before + 1, (
            "one appended transition per flip; got %r" % (history,)
        )
        last = history[-1]
        assert (last["from"], last["to"]) == ("verified", "needs_review"), last
        assert str(scenario["change_event_id"]) in json.dumps(last["reason"]), (
            "the flip records the change_event_id: %r" % (last["reason"],)
        )

        event = change_event_row(scenario["change_event_id"])
        assert {int(item) for item in event["affected_claim_ids"]} == set(flipped)
        assert event["status"] == "report_ready", (
            "applying the report does not resolve the change event; the operator does"
        )

        assert all(
            claim_row(claim_id)["status"] != "verified"
            for claim_id in flipped
        ), "the deterministic service never verifies anything"


def test_applying_the_same_report_twice_records_nothing_new(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        run_investigation(client, scenario["change_event_id"])

        first = apply_impact_report(client, scenario["change_event_id"])
        history_after_first = status_history(scenario["claim_id"])
        assert scenario["claim_id"] in first

        second = apply_impact_report(client, scenario["change_event_id"])
        assert second == [], "re-applying a report must be a no-op; got %r" % (second,)
        assert status_history(scenario["claim_id"]) == history_after_first
        assert claim_row(scenario["claim_id"])["status"] == "needs_review"


def test_change_event_resolves_after_operator_redecision(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        run_investigation(client, scenario["change_event_id"])

        event = change_event_row(scenario["change_event_id"])
        assert event["status"] == "report_ready", event["status"]
        assert event["resolved_at"] is None

        apply_impact_report(client, scenario["change_event_id"])
        edit(client, scenario["claim_id"], "20")
        approve(client, scenario["claim_id"])

        resolved = change_event_row(scenario["change_event_id"])
        assert resolved["status"] == "resolved", (
            "the event resolves once the operator re-decides the affected claims: %r"
            % (resolved["status"],)
        )
        assert resolved["resolved_at"] is not None
