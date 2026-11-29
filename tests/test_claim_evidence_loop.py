"""The human loop over a claim and the passages it cites.

Claim: approve → verified; reject → rejected (reason required, final).
Evidence link: supports / contradicts / insufficient by a person; a withdrawn
support returns a verified claim to needs_review so it cannot publish on it.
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
from tests.review_helpers import claim_row, manual_claim, status_history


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
