"""P7 — a verified claim must be traceable: passage, position, evidence id, hash.

Two surfaces are pinned here, per ``docs/decisions-log.md`` D-038:

* ``GET /api/claims/{id}/evidence`` returns each cited unit with its **verbatim
  text** and **where it came from** — document title, doc type, version number,
  page / sheet+row+col locator, character offsets, evidence id and unit hash —
  so the review surface can mark the matched part and name the page;
* the operator page ``/evidence`` renders that claim detail, while the public
  passport keeps showing only the source *name and position* under each value
  (never the passage text — AT-015), and now does so without the X-Ray toggle.
"""

from __future__ import annotations

from pathlib import Path

from tests.extraction_helpers import (
    claims,
    create_product,
    evidence_for,
    make_client,
    process,
    upload,
    wait_for_claims,
    wait_for_versions,
)

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def _read(relative: str) -> str:
    path = FRONTEND / relative
    assert path.is_file(), f"missing frontend file {path.relative_to(FRONTEND)}"
    return path.read_text(encoding="utf-8")


def test_claim_evidence_names_the_passage_and_the_page_it_came_from(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")

    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        claim = next(
            claim for claim in found if claim["field_key"] == "net_mass_kg"
        )
        units = evidence_for(client, claim["id"])
        assert units, "the mass claim cites no evidence unit"

        unit = units[0]
        assert unit["verbatim_text"], "the cited passage must be returned verbatim"
        assert "1.42" in unit["verbatim_text"]

        # Where it came from, not just what it said.
        assert unit["document_title"], "the unit must name its document"
        assert unit["doc_type"], "the unit must carry the document type"
        assert unit["version_no"] == 1
        assert unit["document_version_id"]
        locator = unit["locator"]
        assert isinstance(locator, dict) and int(locator.get("page") or 0) >= 1, locator

        # The immutable-unit identity.
        assert isinstance(unit["unit_hash"], str) and len(unit["unit_hash"]) == 64
        assert unit["evidence_id"]
        assert unit["char_start"] is not None
        assert unit["char_end"] > unit["char_start"]
        assert unit["assessment"] in {"supports", "contradicts", "insufficient"}


def test_claim_detail_payload_is_reachable_through_the_shared_client():
    client = _read("lib/api.ts")
    assert "/api/claims/${claimId}/evidence" in client
    assert "ClaimEvidenceUnit" in client


def test_evidence_page_renders_the_cited_passage_marked_with_its_locator_and_hash():
    page = _read("app/evidence/page.tsx")
    assert "Claims &amp; cited passages" in page
    assert "api\n      .claimEvidence(" in page or ".claimEvidence(" in page
    assert "verbatim_text" in page, "the passage is rendered from the payload"
    assert "<mark" in page, "the matched part of the passage is marked"
    assert "unit_hash" in page, "the unit hash is shown"
    assert "evidence #" in page, "the evidence id is shown"
    assert "locatorChips" in page, "the page/sheet/row/col chips are built"
