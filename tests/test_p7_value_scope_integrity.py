"""P7 — a published value is whole, and its scope is what the row says.

Two defects the buyer passport surfaced (``docs/decisions-log.md`` D-040):

1. **A wrapped line truncated a text value.** The AMB Series overview prints
   ``… Québec aluminium (6061-T6) for`` / ``lightweight stiffness and corrosion
   resistance.`` and the reader kept only the first line, so the published
   ``main_materials`` ended mid-sentence.
2. **A spreadsheet value inherited no scope.** The draft DPP records
   ``Recycled content | 0.3 | source: Alumarel fiche technique | comment:
   typical value`` and ``Carbon footprint - aluminium | 2.1 | source: Alumarel
   fiche technique``. Reading the value cell alone tagged both ``product_level``,
   so the passport printed ``Verified`` for a supplier's typical figure — the
   brief's rule is that a supplier's recycled % is not the product's.
"""

from __future__ import annotations

from pathlib import Path

from backend.app.ingestion.extraction import extract_candidates

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"

#: The AMB-230 section of the overview, laid out exactly as the PDF wraps it.
OVERVIEW_PAGE = """• AMB-230 — TIG-Welded Aluminium Sensor Bracket (1.42 kg)
• Material & Construction: Precision TIG-welded low-carbon Québec aluminium (6061-T6) for
lightweight stiffness and corrosion resistance.
• Finish: Corrosion-resistant industrial powder coat.
• AMB-240 — Hybrid Steel/Aluminium Isolated Equipment Mount (7.1 kg)
• Material & Construction: Multi-material assembly pairing steel with aluminium.
"""

DPP_SHEET = "DPP fields"

#: Rows of ``DPP_Data_Draft_AMB-230_Paul.xlsx`` (column → cell text).
DPP_ROWS: dict[int, list[tuple[str, str]]] = {
    5: [
        ("B", "Product name"),
        ("C", "TIG-welded aluminium sensor bracket"),
        ("E", "Drawing AMB-230-D01 Rev A"),
        ("F", "done"),
    ],
    14: [
        ("B", "Recycled content"),
        ("C", "0.3"),
        ("E", "Alumarel fiche technique"),
        ("F", "done"),
        ("G", "typical value"),
    ],
    15: [
        ("B", "Carbon footprint - aluminium"),
        ("C", "2.1"),
        ("D", "kg CO2e/kg"),
        ("E", "Alumarel fiche technique"),
        ("F", "done"),
    ],
    18: [
        ("B", "Country of manufacture"),
        ("C", "Canada"),
        ("F", "done"),
    ],
}


def _page_unit(text: str, page: int = 1) -> dict:
    return {
        "id": 1,
        "text": text,
        "locator_type": "page",
        "locator": {"page": page},
        "char_start": 0,
        "char_end": len(text),
        "unit_hash": "unit-1",
    }


def _cell(unit_id: int, *, row: int, col: str, text: str) -> dict:
    return {
        "id": unit_id,
        "text": text,
        "locator_type": "cell",
        "locator": {"sheet": DPP_SHEET, "row": row, "col": col},
        "unit_hash": f"cell-{row}-{col}",
    }


def _dpp_units(*rows: int) -> list[dict]:
    return [
        _cell(row * 10 + index, row=row, col=col, text=text)
        for row in rows
        for index, (col, text) in enumerate(DPP_ROWS[row])
    ]


def _candidates(units: list[dict], **kwargs) -> list[dict]:
    return extract_candidates(units, product_part_number="AMB-230", **kwargs)


# --- 1. the wrapped value -------------------------------------------------


def test_a_wrapped_material_sentence_is_published_whole():
    materials = [item for item in _candidates([_page_unit(OVERVIEW_PAGE)]) if item["field_key"] == "main_materials"]

    assert len(materials) == 1, [item["value"] for item in materials]
    assert materials[0]["value"] == (
        "Precision TIG-welded low-carbon Québec aluminium (6061-T6) for "
        "lightweight stiffness and corrosion resistance."
    )


def test_the_wrapped_value_stops_at_the_next_bullet():
    value = str(
        [
            item
            for item in _candidates([_page_unit(OVERVIEW_PAGE)])
            if item["field_key"] == "main_materials"
        ][0]["value"]
    )

    assert "Finish" not in value
    assert "powder coat" not in value
    assert value.endswith("corrosion resistance.")


def test_a_finished_line_is_never_joined_to_the_next_one():
    text = (
        "Material & Construction: Aluminium 6061-T6 angle 50x50x6 + plate 6 mm\n"
        "4 x M6x16 stainless A2 screws (Taiwan)\n"
    )

    materials = [
        item for item in _candidates([_page_unit(text)]) if item["field_key"] == "main_materials"
    ]

    assert materials[0]["value"] == "Aluminium 6061-T6 angle 50x50x6 + plate 6 mm"


# --- 2. the scope the row states ------------------------------------------


def test_a_draft_row_marked_typical_is_supplier_typical():
    """Recycled content: the row's comment says the supplier figure is typical."""
    recycled = [
        item
        for item in _candidates(_dpp_units(14))
        if item["field_key"] == "recycled_content"
    ]

    assert [(item["value"], item["unit"], item["evidence_scope"]) for item in recycled] == [
        (30, "%", "supplier_typical")
    ]


def test_a_draft_row_sourced_from_a_supplier_datasheet_is_supplier_typical():
    """Carbon footprint: no comment, but the row's source is the supplier fiche."""
    carbon = [
        item
        for item in _candidates(_dpp_units(15))
        if item["field_key"] == "carbon_footprint_per_kg"
    ]

    assert [(item["value"], item["evidence_scope"]) for item in carbon] == [
        (2.1, "supplier_typical")
    ]


def test_a_row_without_a_supplier_source_stays_product_level():
    """The guard names the supplier case only; the draft's own facts keep their scope."""
    candidates = _candidates(_dpp_units(5, 18))
    scopes = {
        item["field_key"]: item["evidence_scope"]
        for item in candidates
        if item["field_key"] in {"product_name", "country_of_manufacture"}
    }

    assert scopes == {
        "product_name": "product_level",
        "country_of_manufacture": "product_level",
    }


def test_the_scope_guard_does_not_reach_other_material_rows():
    """A material name sourced from the BOM is still a product-level fact."""
    units = [
        _cell(1, row=9, col="B", text="Main material"),
        _cell(2, row=9, col="C", text="Aluminium 6061-T6 angle + 6061-T651 plate"),
        _cell(3, row=9, col="E", text="BOM"),
        _cell(4, row=9, col="F", text="done"),
    ]

    materials = [
        item for item in _candidates(units) if item["field_key"] == "main_materials"
    ]

    assert materials[0]["evidence_scope"] == "product_level"


# --- 3. what the buyer reads ----------------------------------------------


def test_a_verified_supplier_typical_value_publishes_as_supplier_declared(isolated_env):
    """The passport class and the mandatory disclosure both follow the scope."""
    from backend.app.models import Claim, Product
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
                    value=30,
                    unit="%",
                    evidence_scope="supplier_typical",
                    status="verified",
                    origin="llm",
                    edited_by_operator=False,
                    extraction_meta={},
                )
            )
            session.commit()

            projection = build_projection(session, product)

            assert projection["disclosure_classes"]["recycled_content"] == "supplier-declared"
            assert "supplier-typical value" in projection["status_disclosures"]
        finally:
            session.close()


def test_the_buyer_page_names_a_supplier_typical_value_in_its_own_words():
    # The page that serves /passport/<id> since the static export replaced the
    # dynamic route (D-070).
    page = (FRONTEND / "app/passport/page.tsx").read_text(encoding="utf-8")

    assert 'scope === "supplier_typical"' in page
    assert "Supplier-declared · typical" in page
