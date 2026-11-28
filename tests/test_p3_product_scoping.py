"""Product-scoped prose extraction (plan Part D edge case 1, R14).

The AMB Series overview describes five variants on shared pages. Claims for the
AMB-230 record may only come from the AMB-230 section; other variants' material
descriptions are marketing content for different products, not competing AMB-230
claims (``docs/decisions-log.md`` D-015).
"""

from __future__ import annotations

from backend.app.ingestion.extraction import extract_candidates

OVERVIEW_PAGE = """AMB Series (AMB-210 to AMB-250)
Why Specify the AMB Series?
- Application-Matched Materials: Five distinct configurations spanning structural
carbon steel, 6061-T6 aluminium, hybrid steel/aluminium and stainless steel.
- AMB-210 - Welded Steel Motor-Mount Bracket (3.95 kg)
- Material & Construction: Laser-cut structural carbon steel weldment.
- AMB-220 - Heavy Steel Pivot Mounting Assembly (6.4 kg)
- Material & Construction: Heavy-gauge carbon steel gusseted weldment.
- AMB-230 - TIG-Welded Aluminium Sensor Bracket (1.42 kg)
- Material & Construction: Precision TIG-welded low-carbon Quebec aluminium (6061-T6) with corrosion resistance.
- AMB-240 - Hybrid Steel/Aluminium Isolated Equipment Mount (7.1 kg)
- Material & Construction: Multi-material assembly pairing steel with aluminium.
- AMB-250 - Stainless Washdown Mounting Bracket (2.55 kg)
- Material & Construction: Precision TIG-welded austenitic stainless steel.
"""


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


def test_multi_variant_prose_only_yields_claims_for_the_target_product():
    candidates = extract_candidates(
        [_page_unit(OVERVIEW_PAGE)], product_part_number="AMB-230"
    )
    materials = [item for item in candidates if item["field_key"] == "main_materials"]

    assert len(materials) == 1, [item["value"] for item in materials]
    value = str(materials[0]["value"])
    assert "6061-T6" in value
    lowered = value.lower()
    for other_variant_material in ("carbon steel", "stainless", "hybrid"):
        assert other_variant_material not in lowered
    assert "Five distinct configurations" not in value


def test_target_section_does_not_bleed_into_the_next_variant_heading():
    candidates = extract_candidates(
        [_page_unit(OVERVIEW_PAGE)], product_part_number="AMB-230"
    )
    materials = [item for item in candidates if item["field_key"] == "main_materials"]
    value = str(materials[0]["value"])
    assert "AMB-240" not in value
    assert value.endswith("with corrosion resistance."), value


def test_documents_without_variant_markers_still_extract():
    unit = _page_unit("Product: TIG-welded aluminium sensor bracket\nNet mass: 1.42 kg")
    candidates = extract_candidates([unit], product_part_number="AMB-230")

    assert [item["field_key"] for item in candidates] == ["net_mass_kg"]
    assert candidates[0]["value"] == 1.42
