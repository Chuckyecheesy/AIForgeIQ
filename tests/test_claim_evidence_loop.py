"""The human loop over a claim and the passages it cites.

Claim: approve → verified; reject → rejected (reason required, final, and the
claim leaves the working set).
Evidence link: supports / contradicts / insufficient by a person; a withdrawn
support returns a verified claim to needs_review so it cannot publish on it, and
retires any calculation that depended on it. Edit is the always-available
correction (value, scope, a hand-found citation); override is limited to a real
conflict between documents.
"""

from __future__ import annotations

import json

from tests.extraction_helpers import (
    connect,
    create_product,
    make_client,
    process,
    upload,
    wait_for_claims,
    wait_for_versions,
)
from tests.review_helpers import claim_row, manual_claim, reject, status_history


def _claim_with_evidence(client, fixtures, product_id: int) -> tuple[dict, dict]:
    upload(client, fixtures / "product_spec_sheet.pdf", product_id)
    queued = process(client, product_id)
    wait_for_versions(client, queued)
    wait_for_claims(client, product_id)

    units = client.get(f"/api/evidence?product_id={product_id}").json()["evidence_units"]
    assert units
    claim = manual_claim(
        client,
        product_id,
        "net_mass_kg",
        "1.42",
        evidence_id=units[0]["evidence_id"],
    )
    return claim, units[0]


def test_claim_approve_then_reject_requires_a_reason_and_is_final(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        claim, _unit = _claim_with_evidence(client, fixtures, product_id)

        approved = client.post(
            f"/api/claims/{claim['id']}/approve", json={"actor": "operator"}
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "verified"
        assert status_history(claim["id"])[-1]["to"] == "verified"
        assert status_history(claim["id"])[-1]["reason"]["code"] == "operator_approval"

        blank = client.post(
            f"/api/claims/{claim['id']}/reject", json={"actor": "operator", "reason": "  "}
        )
        assert blank.status_code == 400

        rejected = client.post(
            f"/api/claims/{claim['id']}/reject",
            json={"actor": "operator", "reason": "wrong revision of the drawing"},
        )
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "rejected"
        assert claim_row(claim["id"])["status"] == "rejected"

        again = client.post(
            f"/api/claims/{claim['id']}/approve", json={"actor": "operator"}
        )
        assert again.status_code == 409, "a rejected claim is never re-approved"


def test_evidence_assessment_is_human_and_withdraws_support(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        claim, unit = _claim_with_evidence(client, fixtures, product_id)
        client.post(f"/api/claims/{claim['id']}/approve", json={"actor": "operator"})

        # A non-supporting verdict needs a reason, like a rejection.
        blank = client.post(
            f"/api/claims/{claim['id']}/evidence/{unit['evidence_id']}/assessment",
            json={"assessment": "insufficient", "actor": "operator"},
        )
        assert blank.status_code == 400

        withdrawn = client.post(
            f"/api/claims/{claim['id']}/evidence/{unit['evidence_id']}/assessment",
            json={
                "assessment": "insufficient",
                "reason": "the passage states a different revision",
                "actor": "operator",
            },
        )
        assert withdrawn.status_code == 200, withdrawn.text
        body = withdrawn.json()
        assert body["assessment"] == "insufficient"
        assert body["assessed_by"] == "operator"
        assert body["claim_status"] == "needs_review"
        assert claim_row(claim["id"])["status"] == "needs_review"
        assert status_history(claim["id"])[-1]["reason"]["code"] == (
            "evidence_assessment_override"
        )

        # Confirming support records the judgment but never verifies by itself.
        confirmed = client.post(
            f"/api/claims/{claim['id']}/evidence/{unit['evidence_id']}/assessment",
            json={"assessment": "supports", "actor": "operator"},
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["claim_status"] == "needs_review"

        agent = client.post(
            f"/api/claims/{claim['id']}/evidence/{unit['evidence_id']}/assessment",
            json={"assessment": "supports", "actor": "agent"},
        )
        assert agent.status_code == 403, "agent actors never decide"


def test_rejected_claim_leaves_the_working_set_and_stays_final(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        claim, _unit = _claim_with_evidence(client, fixtures, product_id)

        reject(client, claim["id"], "wrong revision of the drawing")

        listed = client.get(f"/api/products/{product_id}/claims")
        assert listed.status_code == 200
        assert all(row["id"] != claim["id"] for row in listed.json()["claims"]), (
            "a rejected claim is gone from the working set"
        )

        # The decision is still readable for the audit trail.
        audit = client.get(f"/api/products/{product_id}/claims?status=rejected")
        assert any(row["id"] == claim["id"] for row in audit.json()["claims"])

        for action in ("edit", "override", "request-evidence", "defer"):
            revived = client.post(
                f"/api/claims/{claim['id']}/{action}",
                json={"actor": "operator", "value": "2.00", "reason": "revive it"},
            )
            assert revived.status_code == 409, (action, revived.text)
        assert claim_row(claim["id"])["status"] == "rejected"


def test_edit_corrects_a_manual_claim_and_cites_a_passage_by_hand(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        upload(client, fixtures / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        wait_for_claims(client, product_id)
        units = client.get(f"/api/evidence?product_id={product_id}").json()["evidence_units"]
        assert units
        evidence_id = units[0]["evidence_id"]

        # No unit was found for this claim when it was entered.
        claim = manual_claim(client, product_id, "net_mass_kg", "1.24")
        assert claim["evidence_ids"] == []

        edited = client.post(
            f"/api/claims/{claim['id']}/edit",
            json={
                "actor": "operator",
                "value": "1.42",
                "evidence_scope": "product_level",
                "evidence_ids": [evidence_id],
            },
        )
        assert edited.status_code == 200, edited.text
        body = edited.json()
        assert body["value"] == "1.42"
        assert body["evidence_scope"] == "product_level"
        assert body["status"] == "needs_review"
        assert status_history(claim["id"])[-1]["reason"]["added_evidence_ids"] == [evidence_id]

        cited = client.get(f"/api/claims/{claim['id']}/evidence").json()["evidence"]
        assert [unit["evidence_id"] for unit in cited] == [evidence_id]
        assert cited[0]["assessment"] == "supports"
        assert cited[0]["assessed_by"] == "operator"

        missing = client.post(
            f"/api/claims/{claim['id']}/edit",
            json={"actor": "operator", "value": "1.42", "evidence_ids": [999999]},
        )
        assert missing.status_code == 404


def test_override_is_limited_to_a_conflict_between_documents(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "net_mass_kg", "1.24")

        refused = client.post(
            f"/api/claims/{claim['id']}/override",
            json={"actor": "operator", "value": "1.42"},
        )
        assert refused.status_code == 409, refused.text
        assert claim_row(claim["id"])["status"] == "needs_review"

        connection = connect()
        try:
            connection.execute(
                "INSERT INTO claim_conflicts (product_id, field_key, claim_ids) VALUES (?, ?, ?)",
                (product_id, "net_mass_kg", json.dumps([claim["id"]])),
            )
            connection.commit()
        finally:
            connection.close()

        allowed = client.post(
            f"/api/claims/{claim['id']}/override",
            json={"actor": "operator", "value": "1.42"},
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["status"] == "verified"


def test_withdrawing_support_retires_the_dependent_calculation(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        upload(client, fixtures / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        wait_for_claims(client, product_id)
        units = client.get(f"/api/evidence?product_id={product_id}").json()["evidence_units"]
        assert units
        evidence_id = units[0]["evidence_id"]

        carbon = manual_claim(
            client,
            product_id,
            "carbon_footprint_per_kg",
            "8.6",
            evidence_id=evidence_id,
        )
        mass = manual_claim(client, product_id, "net_mass_kg", "1.42")
        for claim in (carbon, mass):
            approved = client.post(
                f"/api/claims/{claim['id']}/approve", json={"actor": "operator"}
            )
            assert approved.status_code == 200, approved.text

        def carbon_rows():
            rows = client.get(f"/api/calculations?product_id={product_id}").json()[
                "calculations"
            ]
            return [row for row in rows if row["formula_key"] == "carbon_footprint_per_part"]

        assert carbon_rows()[-1]["status"] == "approved"

        withdrawn = client.post(
            f"/api/claims/{carbon['id']}/evidence/{evidence_id}/assessment",
            json={
                "assessment": "insufficient",
                "reason": "the passage states another grade's figure",
                "actor": "operator",
            },
        )
        assert withdrawn.status_code == 200, withdrawn.text
        assert withdrawn.json()["claim_status"] == "needs_review"

        assert carbon_rows()[-1]["status"] == "superseded", (
            "a value derived from withdrawn support must stop being approved"
        )
