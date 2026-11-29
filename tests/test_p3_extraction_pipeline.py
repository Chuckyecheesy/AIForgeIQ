"""Phase 3 red baseline — extraction pipeline behaviours beyond the ATs.

Covers the P3 gate items that are not themselves acceptance tests:
classification (doc_type / relevance / language), noise parking, French
verbatim provenance, RuleGrader assessment recording, and the deleted-provider
path where auto-extraction is skipped but evidence stays inspectable
(``specs/requirements.md`` R3, R4, R13; ``specs/testing-and-acceptance.md`` P3).
"""

from __future__ import annotations

from tests.extraction_helpers import (
    claims,
    connect,
    create_product,
    evidence_for,
    field_claims,
    make_client,
    process,
    upload,
    value_text,
    wait_for_claims,
    wait_for_versions,
)


def test_documents_get_doc_type_relevance_and_language(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        spec = upload(
            client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        fiche = upload(client, isolated_env / "fixtures" / "french_fiche.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)

        documents = {
            document["id"]: document
            for document in client.get("/api/documents").json()["documents"]
        }
        spec_document = documents[spec["document_id"]]
        assert spec_document["doc_type"], "classification must assign a doc_type"
        assert spec_document["relevance"] == "relevant"
        assert spec_document["language"] == "en"

        fiche_document = documents[fiche["document_id"]]
        assert fiche_document["doc_type"]
        assert fiche_document["language"] == "fr", (
            "the French fiche must be classified as language=fr"
        )


def test_noise_document_is_parked_and_yields_no_claims(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_noise_document_txt

    make_all(isolated_env / "fixtures")
    make_noise_document_txt(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        noise = upload(
            client, isolated_env / "fixtures" / "noise_document.txt", product_id
        )
        queued = process(client, product_id)
        statuses = wait_for_versions(client, queued)
        assert statuses[noise["version_id"]] == "parked"

        documents = {
            document["id"]: document
            for document in client.get("/api/documents").json()["documents"]
        }
        noise_document = documents[noise["document_id"]]
        assert noise_document["relevance"] == "noise"
        assert noise_document["parked_reason"], "a parked document must state why"

        con = connect()
        try:
            evidence_count = con.execute(
                "SELECT COUNT(*) FROM evidence WHERE document_version_id = ?",
                (noise["version_id"],),
            ).fetchone()[0]
        finally:
            con.close()
        assert evidence_count == 0, "noise must not be indexed"

        assert claims(client, product_id) == []

        search = client.get(
            "/api/search", params={"q": "pizza lunch order", "product_id": product_id}
        )
        assert search.status_code == 200
        document_ids = {result["document_id"] for result in search.json()["results"]}
        assert noise["document_id"] not in document_ids


def test_french_evidence_keeps_verbatim_source_text(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "french_fiche.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        recycled = field_claims(found, "recycled_content")
        assert recycled, "no recycled_content claim extracted from the French fiche"
        claim = [item for item in recycled if "35" in value_text(item)][0]

        units = evidence_for(client, claim["id"])
        assert units
        verbatim = " ".join(str(unit.get("verbatim_text") or "") for unit in units)
        assert "recyclé" in verbatim, (
            "the evidence unit must keep the original French text verbatim; got %r"
            % (verbatim[:200],)
        )


def test_claim_evidence_records_rulegrader_assessment(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        assert found, "no claims to assess"
        for claim in found:
            units = evidence_for(client, claim["id"])
            assert units, "claim %r has no evidence links" % (claim["field_key"],)
            for unit in units:
                assert unit.get("assessment") in {
                    "supports",
                    "contradicts",
                    "insufficient",
                }, unit
                assert unit.get("assessed_by") == "rulegrader", (
                    "the judge must be the deterministic RuleGrader, got %r"
                    % (unit.get("assessed_by"),)
                )


def test_llm_off_skips_extraction_but_keeps_evidence(isolated_env, monkeypatch):
    from tests.fixtures.make_fixtures import make_all

    monkeypatch.setenv("LLM_PROFILE", "off")
    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        spec = upload(
            client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        queued = process(client, product_id)
        statuses = wait_for_versions(client, queued)
        assert statuses[spec["version_id"]] == "complete"

        con = connect()
        try:
            evidence_count = con.execute(
                "SELECT COUNT(*) FROM evidence WHERE document_version_id = ?",
                (spec["version_id"],),
            ).fetchone()[0]
        finally:
            con.close()
        assert evidence_count > 0, "parsing must still produce evidence with providers off"

        assert _claims_or_empty(client, product_id) == [], (
            "LLM_PROFILE=off must skip auto-extraction (manual entry owns that path)"
        )


def _claims_or_empty(client, product_id):
    """Claims list without the "must be non-empty" assertion of the shared helper."""
    response = client.get("/api/products/%d/claims" % product_id)
    assert response.status_code == 200, response.text
    return response.json()["claims"]


def test_ingestion_never_queries_a_retrieval_index(isolated_env, monkeypatch):
    """D-049: extraction is document-scoped; only search/ask/agent retrieve.

    The worker indexes a version's units *after* linking, so a retrieval call
    during extraction would query an index that does not yet hold the document
    being read. Refusing every search entry point must not change ingestion.
    """
    from backend.app.retrieval import indexing, pipeline
    from tests.fixtures.make_fixtures import make_all

    calls: list[str] = []

    def refuse(*args, **kwargs):
        calls.append("search")
        raise AssertionError("ingestion must not query a retrieval index (D-049)")

    monkeypatch.setattr(pipeline, "search", refuse)
    monkeypatch.setattr(indexing.BM25Index, "search", refuse)
    monkeypatch.setattr(indexing.VectorIndex, "search", refuse)

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

    assert found, "extraction must still produce claims with retrieval refused"
    assert calls == [], "ingestion called a retrieval index %d time(s)" % len(calls)


def test_each_candidate_is_graded_against_the_unit_it_cites(isolated_env, monkeypatch):
    """D-049: RuleGrader sees the citing passage, never a corpus neighbour."""
    from backend.app.providers import judge as judge_module
    from tests.fixtures.make_fixtures import make_all

    original = judge_module.RuleGrader.assess_support
    graded: list[tuple[str, str]] = []

    def record(self, question, unit_text, candidate_value):
        graded.append((str(question), str(unit_text)))
        return original(self, question, unit_text, candidate_value)

    monkeypatch.setattr(judge_module.RuleGrader, "assess_support", record)

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        uploaded = upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

    con = connect()
    try:
        links = con.execute(
            "SELECT c.field_key AS field_key, e.text AS text "
            "FROM claims c "
            "JOIN claim_evidence ce ON ce.claim_id = c.id "
            "JOIN evidence e ON e.id = ce.evidence_id "
            "WHERE c.product_id = ?",
            (product_id,),
        ).fetchall()
        version_texts = {
            row["text"]
            for row in con.execute(
                "SELECT text FROM evidence WHERE document_version_id = ?",
                (uploaded["version_id"],),
            )
        }
    finally:
        con.close()

    assert graded, "no candidate was graded"
    assert len(links) == len(found), "every claim must carry exactly one evidence link"
    assert len(graded) == len(links), (
        "every candidate is graded exactly once, against the unit it cites"
    )

    graded_pairs = set(graded)
    for link in links:
        assert (link["field_key"], link["text"]) in graded_pairs, (
            "claim %r was not graded against the passage it cites"
            % (link["field_key"],)
        )
    assert all(unit_text in version_texts for _question, unit_text in graded), (
        "a candidate was graded against a passage from outside the ingested document"
    )
