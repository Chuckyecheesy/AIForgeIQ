"""P7 — a published value shows its source under it, without a toggle.

The public passport names the source of every field it publishes — document,
doc type and page (or sheet/row/col) — directly beneath the value, so a
``verified`` chip never travels alone. The under-review list keeps its toggle,
and the cited passage text stays operator-only (AT-015,
``docs/decisions-log.md`` D-038).
"""

from __future__ import annotations

from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def _read(relative: str) -> str:
    path = FRONTEND / relative
    assert path.is_file(), f"missing frontend file {path.relative_to(FRONTEND)}"
    return path.read_text(encoding="utf-8")


def test_buyer_passport_shows_each_source_under_its_value_without_the_toggle():
    page = _read("app/passport/[public_id]/page.tsx")
    # Provenance is part of the field, not something a toggle uncovers.
    assert "fieldSources.length ? <SourceList" in page
    assert "xray && fieldSources" not in page
    # The toggle now owns the under-review list only.
    assert "gap_disclosures" in page
    # The passage never reaches the public surface, and no internal endpoint is called.
    assert "verbatim_text" not in page
    for internal in ("/api/claims", "/api/products", "/api/search", "/api/change-events"):
        assert internal not in page, f"public passport page must not call {internal}"


def test_under_review_fields_are_grouped_by_block_card():
    page = _read("app/passport/[public_id]/page.tsx")
    # Grouped under the same four cards as the published values.
    assert "under_review" in page
    assert "underReviewGroups" in page
    # The flat payload list survives as the fallback for older snapshots.
    assert "gap_disclosures" in page


def test_under_review_card_keeps_acronyms_capitalised():
    page = _read("app/passport/[public_id]/page.tsx")
    assert 'hs: "HS"' in page, "hs_code must print HS code, not Hs code"
