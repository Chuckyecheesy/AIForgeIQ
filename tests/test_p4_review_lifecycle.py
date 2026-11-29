"""Phase 4 red baseline — review lifecycle (approve / reject / edit / manual entry).

Acceptance: AT-006 (approve flips status), plus the lifecycle rules from
``specs/claim-lifecycle.md``: reject requires a reason, edits keep the original
value in history and return the claim to ``needs_review``, manual entry is the
degraded-mode path, conflict resolution approves one claim and rejects the rest,
and completeness is verified fields / 25.
"""

from __future__ import annotations

from tests.extraction_helpers import (
    create_product,
    make_client,
    process,
    upload,
    wait_for_claims,
    wait_for_versions,
)
from tests.review_helpers import (
    approve,
    claim_row,
    conflict_ids,
    conflict_row,
    edit,
    manual_claim,
    product_summary,
    reject,
    resolve_conflict,
    status_history,
)


def test_at006_approve_flips_status_and_appends_history(isolated_env):
    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "product_name", "Sensor bracket")

        assert claim["status"] == "needs_review"
        assert claim["origin"] == "manual"

        approved = approve(client, claim["id"])
        assert approved["status"] == "verified"
        assert claim_row(claim["id"])["status"] == "verified"

        transitions = [(item["from"], item["to"]) for item in status_history(claim["id"])]
        assert ("needs_review", "verified") in transitions
        assert transitions[0] == (None, "needs_review")


def test_reject_requires_a_reason_and_keeps_it_in_history(isolated_env):
    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "net_mass_kg", "1.24")

        missing_reason = client.post(f"/api/claims/{claim['id']}/reject", json={})
        assert missing_reason.status_code in (400, 422), missing_reason.text

        rejected = reject(client, claim["id"], "draft value has no source")
        assert rejected["status"] == "rejected"
        assert claim_row(claim["id"])["status"] == "rejected"

        reasons = [item["reason"] for item in status_history(claim["id"])]
        assert any("draft value has no source" in str(reason) for reason in reasons)


def test_operator_edit_preserves_original_and_returns_to_review(isolated_env):
    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "recycled_content", "35")

        edited = edit(client, claim["id"], "20")
        assert str(edited["value"]) == "20"
        assert edited["status"] == "needs_review"
        assert edited["edited_by_operator"] is True

        stored = claim_row(claim["id"])
        assert str(stored["value"]) in {"20", "20.0"}
        assert stored["edited_by_operator"] == 1

        history = status_history(claim["id"])
        assert any(
            "35" in str(item["reason"]) and item["to"] == "needs_review" for item in history
        ), "the original value must remain in the appended history"

        assert approve(client, claim["id"])["status"] == "verified"


def test_manual_entry_can_link_an_existing_evidence_unit(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        extracted = wait_for_claims(client, product_id)
        with_evidence = [claim for claim in extracted if claim["evidence_ids"]]
        assert with_evidence, "extraction must link evidence before manual entry links it"
        evidence_id = with_evidence[0]["evidence_ids"][0]

        claim = manual_claim(
            client,
            product_id,
            "net_mass_kg",
            "1.42",
            evidence_id=evidence_id,
        )
        assert claim["evidence_ids"] == [evidence_id]
        assert claim["status"] == "needs_review"


def test_conflict_resolution_approves_one_and_rejects_the_rest(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_draft_dpp_xlsx

    make_all(isolated_env / "fixtures")
    make_draft_dpp_xlsx(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        upload(client, isolated_env / "fixtures" / "draft_dpp_data.xlsx", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        wait_for_claims(client, product_id)

        assert conflict_ids(), "the conflicting mass claims must produce a conflict row"
        conflict_id = conflict_ids()[0]
        claim_ids = conflict_row(conflict_id)["claim_ids"]
        assert len(claim_ids) >= 2

        listed = client.get(f"/api/products/{product_id}/claims").json()["claims"]
        mass = {
            str(claim["value"]): claim["id"]
            for claim in listed
            if claim["field_key"] == "net_mass_kg"
        }
        approved_id = mass["1.42"]
        rejected_ids = [claim_id for claim_id in claim_ids if claim_id != approved_id]
        assert rejected_ids

        resolve_conflict(
            client, conflict_id, approved_id, rejected_ids, "spec sheet is the drawing of record"
        )

        stored_conflict = conflict_row(conflict_id)
        assert stored_conflict["resolved_at"] is not None
        resolution = stored_conflict["resolution"]
        if isinstance(resolution, str):
            import json

            resolution = json.loads(resolution)
        assert resolution["approved_claim_id"] == approved_id
        assert resolution["rejected_claim_ids"] == rejected_ids
        assert "spec sheet" in str(resolution.get("operator_reason", ""))

        assert claim_row(approved_id)["status"] == "verified"
        for claim_id in rejected_ids:
            assert claim_row(claim_id)["status"] == "rejected"


def test_completeness_recomputes_on_verification(isolated_env):
    with make_client() as client:
        product_id = create_product()
        empty = product_summary(client, product_id)
        assert empty["completeness_pct"] == 0
        assert set(empty["blocks"]) == {"identity", "materials", "origin", "sustainability"}
        # The review surface groups claims by passport block, so the summary
        # must carry field -> block for the picker and the grouped list.
        assert len(empty["field_blocks"]) == 25
        assert empty["field_blocks"]["product_name"] == "identity"
        assert empty["field_blocks"]["net_mass_kg"] == "materials"
        assert empty["field_blocks"]["carbon_footprint_per_part"] == "sustainability"

        claim = manual_claim(client, product_id, "product_name", "Sensor bracket")
        approve(client, claim["id"])

        summary = product_summary(client, product_id)
        assert summary["blocks"]["identity"]["verified"] == 1
        assert summary["completeness_pct"] == 4.0  # 1 verified field / 25
        assert summary["blocks"]["materials"]["verified"] == 0
