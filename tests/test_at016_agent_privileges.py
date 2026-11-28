"""Phase 4 red baseline — AT-016: no agent path can approve or publish.

Deterministic code owns approvals, status transitions and publication
(``specs/claim-lifecycle.md`` ownership rule). The human-only endpoints reject a
non-operator actor label, so an agent/LLM integration cannot smuggle a status
change or a publication through the review API. The full read-only agent tool
boundary lands with the Change Impact Agent (P5); this test pins the API guard.
"""

from __future__ import annotations

from tests.extraction_helpers import create_product, make_client
from tests.review_helpers import (
    approve,
    claim_row,
    manual_claim,
    passport_rows,
    publish,
)

BLOCK_FIELDS = {
    "product_name": "TIG-welded aluminium sensor bracket",
    "net_mass_kg": "1.42",
    "country_of_manufacture": "Canada",
    "recycled_content": "30",
}


def test_agent_actor_cannot_approve_a_claim(isolated_env):
    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "product_name", "Sensor bracket")

        blocked = client.post(
            f"/api/claims/{claim['id']}/approve", json={"actor": "agent"}
        )
        assert blocked.status_code == 403, blocked.text
        assert claim_row(claim["id"])["status"] == "needs_review"

        # The human path still works.
        assert approve(client, claim["id"])["status"] == "verified"


def test_agent_actor_cannot_publish_a_passport(isolated_env):
    with make_client() as client:
        product_id = create_product()
        for field_key, value in BLOCK_FIELDS.items():
            approve(client, manual_claim(client, product_id, field_key, value)["id"])

        blocked = publish(client, product_id, actor="change-impact-agent")
        assert blocked.status_code == 403, blocked.text
        assert passport_rows(product_id) == []
