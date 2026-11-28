from pathlib import Path

import pytest


@pytest.fixture
def fixture_dir(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    return make_all(tmp_path)


def _bytes(fixture_dir, name):
    return (fixture_dir / name).read_bytes()


def test_parse_xlsx_indexes_every_sheet(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document(
        "manufacturing_record.xlsx", _bytes(fixture_dir, "manufacturing_record.xlsx")
    )
    units = result["units"]
    sheets = {u["locator"]["sheet"] for u in units if isinstance(u["locator"], dict)}
    assert sheets == {"AMB-230", "AMB-210"}
    assert len(units) >= 2


def test_parse_xlsx_units_carry_sheet_row_col_provenance(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document(
        "manufacturing_record.xlsx", _bytes(fixture_dir, "manufacturing_record.xlsx")
    )
    target = [u for u in result["units"] if "1.42" in (u["text"] or "")]
    assert target, "no unit carries the 1.42 value"
    unit = target[0]
    assert unit["locator_type"] in {"sheet", "row", "cell"}
    assert unit["locator"]["sheet"] == "AMB-230"
    assert "row" in unit["locator"] or "col" in unit["locator"]
    assert len(unit["unit_hash"]) == 64
