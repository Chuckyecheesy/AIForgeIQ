from pathlib import Path

import pytest


@pytest.fixture
def fixture_dir(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    return make_all(tmp_path)


def test_parse_plaintext_yields_line_units(fixture_dir):
    from backend.app.parsing import parse_document

    result = parse_document(
        "plaintext_notes.txt", (fixture_dir / "plaintext_notes.txt").read_bytes()
    )
    units = result["units"]
    assert units
    for u in units:
        assert u["locator_type"] == "line"
        assert isinstance(u["locator"], dict) and "line" in u["locator"]
        assert u["text"]
        assert len(u["unit_hash"]) == 64
    joined = " ".join(u["text"] for u in units)
    source = (fixture_dir / "plaintext_notes.txt").read_text(encoding="utf-8")
    for line in source.splitlines():
        if line.strip():
            assert line in joined
