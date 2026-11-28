import json
from pathlib import Path

import pytest


@pytest.fixture
def fixture_dir(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    return make_all(tmp_path)


def _pdf_bytes(fixture_dir, name):
    return (fixture_dir / name).read_bytes()


def test_parse_pdf_returns_page_level_units(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document("product_spec_sheet.pdf", _pdf_bytes(fixture_dir, "product_spec_sheet.pdf"))
    units = result["units"]
    assert isinstance(units, list) and len(units) >= 2
    pages = {u["locator"]["page"] for u in units if u["locator_type"] == "page"}
    assert 1 in pages and 2 in pages
    for u in units:
        assert u["locator_type"] == "page"
        assert isinstance(u["locator"], dict)
        assert isinstance(u["char_start"], int) and isinstance(u["char_end"], int)
        assert u["char_start"] >= 0 and u["char_end"] > u["char_start"]
        assert u["text"]
        assert len(u["unit_hash"]) == 64
        assert u["text_en"] is None or isinstance(u["text_en"], str)


def test_pdf_units_keep_french_verbatim(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document("french_fiche.pdf", _pdf_bytes(fixture_dir, "french_fiche.pdf"))
    joined = " ".join(u["text"] for u in result["units"])
    assert "Teneur en aluminium recyclé : 35 %" in joined
    assert "Alliage : 6061-T6" in joined


def test_parse_pdf_unit_hashes_are_stable_and_distinct(fixture_dir):
    from backend.app.parsing import parse_document

    content = _pdf_bytes(fixture_dir, "product_spec_sheet.pdf")
    first = [u["unit_hash"] for u in parse_document("product_spec_sheet.pdf", content)["units"]]
    second = [u["unit_hash"] for u in parse_document("product_spec_sheet.pdf", content)["units"]]
    assert first == second
    assert len(set(first)) == len(first)


def test_parse_blank_scan_pdf_yields_no_units(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document("blank_scan.pdf", _pdf_bytes(fixture_dir, "blank_scan.pdf"))
    assert result["units"] == []
