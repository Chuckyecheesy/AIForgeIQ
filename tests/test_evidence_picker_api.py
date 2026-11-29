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
