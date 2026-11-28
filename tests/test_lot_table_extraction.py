"""Per-lot environmental tables must extract as lot-scoped claims.

Binding behaviour (``docs/decisions-log.md`` D-025, ``specs/document-ingestion.md``):

* a flattened ``Numéro de lot`` table yields one ``supplier_lot`` claim per row
  for recycled content and carbon footprint (lot 26-0611 → 0 % / 8,6 kg CO2e/kg);
* its header labels are never read as a scalar value — the lot number
  ``26-0611`` must not become ``carbon_footprint_per_kg = 26``;
* lot-scoped claims never create ``claim_conflicts`` (different batches, one
  field), while the supplier-typical scalar still does;
* a revision that adds per-lot rows makes the change-impact report name the
  superseded, verified supplier-typical claim as affected and recommend flipping
  it to needs_review.
"""

from __future__ import annotations

from types import SimpleNamespace

from backend.app.agent.graph import _build_report
from backend.app.ingestion.extraction import extract_candidates
from backend.app.ingestion.linking import is_conflict_comparable
from backend.app.models import Claim, Product

#: Flat text of the revised Alumarel fiche (rev2026-05), line for line.
LOT_PAGE = """FICHE TECHNIQUE
Révision
2026-05-20
Contenu recyclé
typique
30 %
Empreinte carbone
typique
2,1 kg CO2e/kg
Données environnementales
Les valeurs environnementales doivent être déclarées par lot
Valeurs environnementales par lot
Numéro de lot
Contenu recyclé
Empreinte carbone
26-0204
30 %
2,1 kg CO2e/kg
26-0611
0 %
8,6 kg CO2e/kg
26-0877
35 %
1,9 kg CO2e/kg
"""


def _page_unit(text: str) -> dict:
    return {"id": 1, "text": text, "locator_type": "page", "locator": {"page": 1}}


def _values(claims: list[dict], field_key: str) -> set[tuple[str, str]]:
    return {
        (str(claim["value"]), claim["evidence_scope"])
        for claim in claims
        if claim["field_key"] == field_key
    }


def test_lot_table_yields_lot_scoped_claims_per_row():
    claims = extract_candidates([_page_unit(LOT_PAGE)])

    assert _values(claims, "recycled_content") >= {
        ("30", "supplier_typical"),
        ("30", "supplier_lot"),
        ("0", "supplier_lot"),
        ("35", "supplier_lot"),
    }
    assert _values(claims, "carbon_footprint_per_kg") >= {
        ("2.1", "supplier_typical"),
        ("2.1", "supplier_lot"),
        ("8.6", "supplier_lot"),
        ("1.9", "supplier_lot"),
    }


def test_lot_number_is_never_read_as_a_value():
    claims = extract_candidates([_page_unit(LOT_PAGE)])

    bogus = [
        claim
        for claim in claims
        if claim["field_key"] == "carbon_footprint_per_kg" and str(claim["value"]) == "26"
    ]
    assert bogus == [], "the lot id 26-0611 must not become a carbon value"

    lot_claims = [claim for claim in claims if claim["evidence_scope"] == "supplier_lot"]
    assert lot_claims, "per-lot rows must produce claims"
    assert all("26-" in claim["raw_value"] for claim in lot_claims)


def test_lot_scoped_claims_are_not_conflict_comparable():
    lot_claim = Claim(
        product_id=1,
        field_key="recycled_content",
        value=0,
        unit="%",
        evidence_scope="supplier_lot",
        status="extracted",
        origin="llm",
        extraction_meta={},
    )
    typical_claim = Claim(
        product_id=1,
        field_key="recycled_content",
        value=30,
        unit="%",
        evidence_scope="supplier_typical",
        status="extracted",
        origin="llm",
        extraction_meta={},
    )

    assert is_conflict_comparable(lot_claim) is False
    assert is_conflict_comparable(typical_claim) is True


def test_public_projection_discloses_a_verified_lot_value(isolated_env):
    """A verified lot value reaches the passport only with its disclosure."""
    from backend.app.review import build_projection
    from tests.extraction_helpers import create_product, make_client

    with make_client() as client:
        product_id = create_product()
        session = client.app.state.session_factory()
        try:
            product = session.get(Product, product_id)
            session.add(
                Claim(
                    product_id=product_id,
                    field_key="recycled_content",
                    value=0,
                    unit="%",
                    evidence_scope="supplier_lot",
                    status="verified",
                    origin="llm",
                    edited_by_operator=False,
                    extraction_meta={"lot": "26-0611"},
                )
            )
            session.commit()

            projection = build_projection(session, product)

            assert projection["blocks"]["sustainability"]["fields"]["recycled_content"] == {
                "value": 0,
                "unit": "%",
                "evidence_scope": "supplier_lot",
            }
            assert "supplier-lot value" in projection["status_disclosures"]
        finally:
            session.close()


def _claim_row(claim_id: int, value, scope: str, status: str) -> dict:
    return {
        "id": claim_id,
        "field_key": "recycled_content",
        "value": value,
        "unit": "%",
        "evidence_scope": scope,
        "status": status,
        "source_document_version_id": 4,
        "evidence_ids": [119],
    }


def test_per_lot_rows_flag_the_verified_typical_claim_once():
    old_claims = [_claim_row(22, 30, "supplier_typical", "verified")]
    new_claims = [
        _claim_row(34, 30, "supplier_typical", "extracted"),
        _claim_row(40, 0, "supplier_lot", "extracted"),
        _claim_row(41, 35, "supplier_lot", "extracted"),
    ]

    report = _build_report(
        SimpleNamespace(id=1), old_claims=old_claims, new_claims=new_claims
    )

    assert [
        (entry["old"]["value"], entry["new"]["value"]) for entry in report["changed_values"]
    ] == [(30, 0)], "one change per superseded claim, not one per lot row"
    assert [claim["claim_id"] for claim in report["affected_claims"]] == [22]
    assert report["affected_claims"][0]["severity"] == "high"
    assert report["recommended_actions"] == [
        {"action": "flip_to_needs_review", "targets": [22]}
    ]
    assert report["applicability_findings"], (
        "supplier-lot evidence raises the applicability question, it does not settle it"
    )
