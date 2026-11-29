"""The manual-claim evidence picker: which evidence units a claim may cite.

``GET /api/evidence`` is the read behind the picker. It must stay scoped to the
product's own corpus (ingested documents plus web-research sources), mark
external-research support, and hand back units ``POST /api/claims`` accepts.
"""

from __future__ import annotations

from tests.extraction_helpers import (
    connect,
    create_product,
    make_client,
    process,
    upload,
    wait_for_claims,
    wait_for_versions,
)
from tests.review_helpers import manual_claim


def _prepare(client, fixtures, product_id: int, filename: str = "product_spec_sheet.pdf") -> dict:
    uploaded = upload(client, fixtures / filename, product_id)
    queued = process(client, product_id)
    wait_for_versions(client, queued)
    wait_for_claims(client, product_id)
    return uploaded


def test_picker_lists_the_product_evidence_and_the_claim_can_cite_it(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        uploaded = _prepare(client, fixtures, product_id)

        response = client.get(f"/api/evidence?product_id={product_id}")
        assert response.status_code == 200, response.text
        units = response.json()["evidence_units"]
        assert units, "the ingested spec sheet must have evidence units"

        first = units[0]
        assert first["document_id"] == uploaded["document_id"]
        assert first["document_title"]
        assert first["version_no"] == 1
        assert first["external_research"] is False
        assert first["snippet"]

        claim = manual_claim(
            client,
            product_id,
            "net_mass_kg",
            "1.42",
            evidence_id=first["evidence_id"],
        )
        assert claim["evidence_ids"] == [first["evidence_id"]]


def test_picker_text_filter_narrows_to_matching_passages(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        _prepare(client, fixtures, product_id)

        response = client.get(f"/api/evidence?product_id={product_id}&q=mass")
        assert response.status_code == 200, response.text
        units = response.json()["evidence_units"]
        assert units
        assert all("mass" in unit["snippet"].lower() for unit in units)


def test_picker_never_lists_another_products_evidence(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_draft_dpp_xlsx

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)
    make_draft_dpp_xlsx(fixtures)

    with make_client() as client:
        first_product = create_product()
        second_product = create_product("AMB-999", "LH-SB-0999")
        first_document = _prepare(client, fixtures, first_product)
        # Distinct bytes: the upload route skips an identical sha256 entirely.
        second_document = _prepare(client, fixtures, second_product, "draft_dpp_data.xlsx")

        units = client.get(f"/api/evidence?product_id={first_product}").json()[
            "evidence_units"
        ]
        assert units
        assert {unit["document_id"] for unit in units} == {first_document["document_id"]}
        assert second_document["document_id"] != first_document["document_id"]


# A page-sized unit: the whole page is stored as one evidence row, but only one
# sentence is the part worth citing. Shaped like the seed corpus's spec sheet.
PAGE = (
    "Fictitious company created for the K-Dub Hacks 2026 FABIE challenge tracks. "
    "Not a real business; all figures are illustrative. "
    "Specification summary for AMB-230: 120 80 FRONT VIEW, 60 SIDE VIEW, all dimensions "
    "in mm, tolerances plus or minus 0.5 machined and plus or minus 1.0 fabricated "
    "(Quebec), Canada. Fasteners: 4 x M6x16 A2 stainless screws (supplied loose) "
    "Filler: ER4043 Finish: Bare, brushed Mass: 1.42 kg. Country of manufacture: Canada."
)

# One long sentence, no boundary before the match: the excerpt must fall back to
# a word-bounded window instead of opening mid-word ("...arel, Quebec)").
RUN_ON = (
    "Fictitious company created for the K-Dub Hacks 2026 FABIE challenge tracks "
    "specification summary 120 80 FRONT VIEW 60 SIDE VIEW all dimensions in mm "
    "tolerances plus or minus 0.5 machined and plus or minus 1.0 fabricated "
    "(Quebec) Fasteners 4 x M6x16 A2 stainless screws supplied loose Filler ER4043 "
    "Finish Bare brushed Mass 1.42 kg Country of manufacture Canada"
)


def test_excerpt_is_the_sentence_that_carries_the_match():
    from backend.app.api.routes.claims import _passage_excerpt

    excerpt = _passage_excerpt(PAGE, "ER4043")
    assert "ER4043" in excerpt
    # The rest of the page is not pasted into the citation (D-106).
    assert "Fictitious company" not in excerpt
    assert "Country of manufacture" not in excerpt
    assert len(excerpt) < len(PAGE) / 2


def test_excerpt_never_opens_or_closes_mid_word():
    from backend.app.api.routes.claims import PREVIEW_CHARS, _passage_excerpt

    excerpt = _passage_excerpt(RUN_ON, "ER4043")
    core = excerpt.strip("\u2026")
    body = " ".join(RUN_ON.split())
    assert core in body, "the excerpt must be a contiguous slice, never reworded"
    start = body.find(core)
    assert start == 0 or body[start - 1] == " ", "the excerpt opens mid-word"
    end = start + len(core)
    assert end == len(body) or body[end] == " ", "the excerpt closes mid-word"
    # The window is PREVIEW_CHARS wide; a word boundary can push it out by one
    # token, but it never becomes the page.
    assert len(core) <= PREVIEW_CHARS + 40, "a long sentence must still be a window, not the page"


def test_excerpt_of_a_cell_is_the_cell():
    from backend.app.api.routes.claims import _passage_excerpt

    assert _passage_excerpt("ER4043", "ER4043") == "ER4043"
    assert _passage_excerpt("Filler: ER4043\nFinish: Bare, brushed\n", "ER4043") == (
        "Filler: ER4043\u2026"
    )


def test_candidate_order_offers_the_value_cell_before_the_page():
    from backend.app.api.routes.claims import _match_order

    candidates = [
        (3, PAGE),  # a page that merely mentions it
        (377, "TIG rod ER4043 (consumable)"),  # a line
        (43, "ER4043"),  # the cell that *is* the value
    ]
    ranked = sorted(candidates, key=lambda row: _match_order(row[1], "ER4043", row[0]))
    assert [row[0] for row in ranked] == [43, 377, 3]


def test_picker_collapses_one_sentence_repeated_across_versions(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        _prepare(client, fixtures, product_id)

        units = client.get(f"/api/evidence?product_id={product_id}&q=mass").json()
        assert units["evidence_units"]
        keys = [
            (unit["document_id"], unit["snippet"].strip("\u2026").strip().lower())
            for unit in units["evidence_units"]
        ]
        assert len(keys) == len(set(keys)), "the same sentence is offered once per document"
        assert all("mass" in unit["snippet"].lower() for unit in units["evidence_units"])


def test_picker_marks_web_research_sources(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)

    with make_client() as client:
        product_id = create_product()
        uploaded = _prepare(client, fixtures, product_id)

        # Web research is ingested as a document with this doc_type; flipping it
        # here exercises the flag without a live provider.
        con = connect()
        try:
            con.execute(
                "UPDATE documents SET doc_type = 'web_research' WHERE id = ?",
                (uploaded["document_id"],),
            )
            con.commit()
        finally:
            con.close()

        units = client.get(f"/api/evidence?product_id={product_id}").json()[
            "evidence_units"
        ]
        assert units
        assert all(unit["external_research"] is True for unit in units)
