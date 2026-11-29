"""The review surface's read contracts: open conflicts and its field vocabulary.

The conflict row is produced by the real ingestion path (two documents
disagreeing about net mass), not inserted by the test, so ``GET
/api/claim-conflicts`` is exercised against what ``detect_conflicts`` writes.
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
    conflict_ids,
    conflict_row,
    manual_claim,
    product_summary,
    resolve_conflict,
)


def test_product_summary_serves_the_review_vocabulary(isolated_env):
    with make_client() as client:
        product_id = create_product()
        summary = product_summary(client, product_id)
        assert "net_mass_kg" in summary["fields"]
        assert summary["scopes"] == [
            "product_level",
            "supplier_lot",
            "supplier_typical",
            "unknown",
        ]


def test_manual_claim_accepts_a_field_from_the_served_vocabulary(isolated_env):
    with make_client() as client:
        product_id = create_product()
        fields = product_summary(client, product_id)["fields"]
        claim = manual_claim(client, product_id, "net_mass_kg", "1.42")
        assert claim["field_key"] in fields
        assert claim["status"] == "needs_review"


def test_open_conflicts_are_listed_and_a_resolved_one_disappears(isolated_env):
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

        ids = conflict_ids()
        assert ids, "two disagreeing mass values must open a conflict"

        listed = client.get(f"/api/claim-conflicts?product_id={product_id}")
        assert listed.status_code == 200
        rows = listed.json()["claim_conflicts"]
        assert sorted(row["id"] for row in rows) == sorted(ids)
        assert rows[0]["field_key"] == "net_mass_kg"
        assert rows[0]["claim_ids"] == conflict_row(ids[0])["claim_ids"]

        claim_ids = rows[0]["claim_ids"]
        approved = next(
            claim["id"]
            for claim in client.get(f"/api/products/{product_id}/claims").json()["claims"]
            if claim["field_key"] == "net_mass_kg" and str(claim["value"]) == "1.42"
        )
        resolve_conflict(
            client,
            ids[0],
            approved,
            [claim_id for claim_id in claim_ids if claim_id != approved],
            "spec sheet is the drawing of record",
        )

        remaining = client.get(f"/api/claim-conflicts?product_id={product_id}")
        assert remaining.status_code == 200
        assert remaining.json()["claim_conflicts"] == []
