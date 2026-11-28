"""Phase 3 regression tests — conflict rules must not over-trigger.

Binding behaviour (``specs/claim-lifecycle.md``, plan Part D edge cases):

* gap signals (``[TBD]``/null) are missing data, never competing values;
* multi-valued fields (material lists, composition, identity aliases, prose)
  legitimately carry several claims and must never produce ``claim_conflicts``;
* a genuine single-valued disagreement (net mass 1.24 vs 1.42 kg) must still
  surface as one unresolved conflict with both claims moved to needs_review.
"""

from __future__ import annotations

from tests.extraction_helpers import (
    claims,
    connect,
    create_product,
    field_claims,
    make_client,
    process,
    upload,
    value_text,
    wait_for_claims,
    wait_for_versions,
)

MULTI_VALUE_FIELDS = {
    "main_materials",
    "other_materials",
    "alloy",
    "composition",
    "product_identifier",
    "product_description",
    "quality_certifications",
    "substances_of_concern",
    "repairability_disassembly",
    "manufacturing_process",
}


def _conflict_rows():
    con = connect()
    try:
        rows = con.execute("SELECT field_key, claim_ids, resolved_at FROM claim_conflicts").fetchall()
        return [dict(row) for row in rows]
    finally:
        con.close()


def test_gap_and_multi_value_claims_never_create_conflicts(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_draft_dpp_xlsx

    make_all(isolated_env / "fixtures")
    make_draft_dpp_xlsx(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        upload(client, isolated_env / "fixtures" / "draft_dpp_data.xlsx", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        conflict_fields = {row["field_key"] for row in _conflict_rows()}
        assert conflict_fields == {"net_mass_kg"}, (
            "only the genuine single-valued mass disagreement may conflict; got %r"
            % (sorted(field for field in conflict_fields if field),)
        )
        assert not (conflict_fields & MULTI_VALUE_FIELDS)
        assert not (conflict_fields & {"carbon_footprint_per_part", "substances_of_concern"})

        gap_claims = [
            claim
            for claim in found
            if claim["field_key"] in {"carbon_footprint_per_part", "substances_of_concern"}
        ]
        assert gap_claims, "the [TBD] rows must still surface as gap signals"
        assert all(claim.get("value") is None for claim in gap_claims)

        mass_values = {value_text(claim) for claim in field_claims(found, "net_mass_kg")}
        assert any("1.24" in value for value in mass_values)
        assert any("1.42" in value for value in mass_values)


def test_material_variants_on_two_pages_do_not_conflict(isolated_env):
    """The spec sheet lists two materials on two pages: both claims, no conflict."""
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        materials = field_claims(found, "main_materials")
        assert len(materials) >= 2, "both material claims must persist"
        assert len({value_text(claim) for claim in materials}) >= 2
        assert _conflict_rows() == [], "multi-valued material claims are not a conflict"
        assert claims(client, product_id)
