"""Phase 6 red baseline — ``POST /api/ask``, the internal grounded-answer endpoint.

R16 (``specs/requirements.md``) and ``specs/api-specification.md`` pin the shape:

* question → Standard RAG retrieval (hybrid + RRF + standard rerank) → token-budget
  ContextSelector → an LLM answer whose citations are evidence ids from the
  selected context, never ids it was not shown;
* ``LLM_PROFILE=off`` degrades to **search parity** (``answer: null``,
  ``result: "provider_off"``, evidence = retrieval results), so the Ask box still
  shows what the corpus says without a provider;
* the citation guard is deterministic and server-side: a cited evidence id
  outside the selected context set is stripped from the answer and *reported*,
  never passed through (no fabricated citations);
* it is an internal operator endpoint (``/api/ask``), never part of the public
  passport URL space.

Nothing here is implemented in this commit: this is the failing contract P6's
implementation has to satisfy (same convention as D-016/D-018).
"""

from __future__ import annotations

import re

#: Fields every search-parity evidence row carries (the ``GET /api/search`` shape).
SEARCH_PARITY_KEYS = {"evidence_id", "locator", "preview", "document_id", "version_no"}

ASK_QUESTION = "What recycled content does the supplier declare?"


class _FabricatingProvider:
    """A provider that cites an evidence id it was never given.

    The guard must not trust it: the id has to be stripped from the answer text
    and reported, or the operator reads a citation that does not exist.
    """

    name = "mock"
    available = True

    def __init__(self, answer: str, cited: list[int]) -> None:
        self._answer = answer
        self._cited = list(cited)

    def answer(self, question, units):
        return {"answer": self._answer, "cited_evidence_ids": self._cited}


def _ingest_baseline(client, tmp_path, product_id: int) -> None:
    """Two corpus documents so retrieval has both a supplier and a product passage."""
    from tests.extraction_helpers import process, upload, wait_for_versions
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    version_ids = [
        upload(client, tmp_path / "fixtures" / name, product_id)["version_id"]
        for name in ("supplier_declaration_v1.pdf", "product_spec_sheet.pdf")
    ]
    process(client, product_id)
    wait_for_versions(client, version_ids)


def _ask(client, product_id: int, question: str = ASK_QUESTION, **extra):
    body = {"product_id": product_id, "question": question, **extra}
    return client.post("/api/ask", json=body)


def test_ask_grounded_citations(isolated_env, tmp_path):
    """The answer cites evidence the server actually selected for it."""
    from tests.extraction_helpers import create_product, make_client

    with make_client() as client:
        product_id = create_product()
        _ingest_baseline(client, tmp_path, product_id)

        response = _ask(client, product_id)
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["result"] == "ok"
        assert body["provider"] == "mock"
        assert body["provider_status"]["llm"] == "mock"
        # The JEV_* family is unset in this fixture, so the judge is RuleGrader.
        assert body["provider_status"]["jev"] == "rule"

        evidence = body["evidence"]
        assert evidence, "a grounded answer must return the context it answered from"
        context_ids = {int(item["evidence_id"]) for item in evidence}

        answer = body["answer"]
        assert isinstance(answer, str) and answer.strip()
        assert "recycl" in answer.lower(), (
            "the answer must be grounded in the retrieved passages, not generic"
        )
        # The quote is the value-carrying segment, not the document header, and a
        # colon inside it ("content: 35 %") never splits it.
        assert "35" in answer, answer

        citations = [int(value) for value in body["citations"]]
        assert citations, "a grounded answer without a citation is not grounded"
        assert set(citations) <= context_ids, "cited an id outside the selected context"

        markers = {int(token) for token in re.findall(r"\[evidence:(\d+)\]", answer)}
        assert markers <= set(citations), "answer cites an id the payload does not"
        assert body["stripped_citations"] == []


def test_ask_provider_off_returns_search_parity(isolated_env, tmp_path, monkeypatch):
    """``LLM_PROFILE=off`` still answers with evidence — just no prose answer."""
    from tests.extraction_helpers import create_product, make_client

    monkeypatch.setenv("LLM_PROFILE", "off")
    with make_client() as client:
        product_id = create_product()
        _ingest_baseline(client, tmp_path, product_id)

        response = _ask(client, product_id)
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["answer"] is None
        assert body["result"] == "provider_off"
        assert body["provider"] == "off"
        assert body["provider_status"]["llm"] == "off"
        assert body["citations"] == []

        evidence = body["evidence"]
        assert evidence, "search parity means the retrieval results, not an empty list"
        for item in evidence:
            assert SEARCH_PARITY_KEYS <= set(item), item


def test_ask_strips_a_citation_outside_the_selected_context(isolated_env, tmp_path):
    """A fabricated citation is removed from the answer and reported, never passed on."""
    from tests.extraction_helpers import create_product, make_client

    foreign_id = 987654
    with make_client() as client:
        product_id = create_product()
        _ingest_baseline(client, tmp_path, product_id)

        client.app.state.llm_provider = _FabricatingProvider(
            f"Supplier declares 35 % recycled aluminium [evidence:{foreign_id}].",
            [foreign_id],
        )

        response = _ask(client, product_id)
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["result"] == "ok"
        assert body["stripped_citations"] == [foreign_id]
        assert body["citations"] == []
        assert f"evidence:{foreign_id}" not in body["answer"]
        assert str(foreign_id) not in body["answer"], (
            "a cited id outside the context set must not survive in the answer"
        )


def test_ask_quotes_the_value_beside_a_spreadsheet_label(isolated_env, tmp_path):
    """A label cell answers nothing; its row's value is quoted alongside it.

    The corpus's DPP draft is a two-column sheet, so the label (``Recycled
    content``) and the value (``30``) are separate one-cell evidence units and
    the value shares no words with the question. Retrieval therefore returns
    the label alone, and quoting it verbatim would answer with a column heading.
    """
    from openpyxl import Workbook

    from tests.extraction_helpers import (
        create_product,
        make_client,
        process,
        upload,
        wait_for_versions,
    )

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "DPP fields"
    sheet["A1"], sheet["B1"], sheet["C1"] = "Field", "Value", "Scope"
    rows = (
        ("Product name", "TIG-welded aluminium sensor bracket", "product_level"),
        ("Product identifier", "AMB-230", "product_level"),
        ("Net mass kg", 1.42, "supplier_typical"),
        ("Main materials", "6061-T6 aluminium", "supplier_typical"),
        ("Country of manufacture", "Canada", "supplier_typical"),
        ("Recycled content", 30, "supplier_typical"),
        ("Carbon footprint per kg", 2.1, "supplier_typical"),
        ("Substances of concern", "none above threshold", "supplier_typical"),
        ("Durability years", 15, "product_level"),
        ("Repairability score", 7.5, "product_level"),
    )
    for offset, (label, value, scope) in enumerate(rows, start=2):
        sheet[f"A{offset}"], sheet[f"B{offset}"], sheet[f"C{offset}"] = label, value, scope

    path = tmp_path / "DPP_Data_Draft.xlsx"
    workbook.save(path)

    with make_client() as client:
        product_id = create_product()
        version_id = upload(client, path, product_id)["version_id"]
        process(client, product_id)
        wait_for_versions(client, [version_id])

        response = _ask(client, product_id)
        assert response.status_code == 200, response.text
        body = response.json()

        answer = body["answer"]
        assert isinstance(answer, str) and answer.strip()
        assert "30" in answer, f"the row's value, not just its label: {answer!r}"
        context_ids = {int(item["evidence_id"]) for item in body["evidence"]}
        assert body["citations"] and set(body["citations"]) <= context_ids
