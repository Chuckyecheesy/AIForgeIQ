"""Web research layer: provenance, degradation and the no-autonomy boundary.

Every test runs offline with a deterministic stand-in provider; the WebRouter
adapter test injects a fake ``web_router`` module, so the verified call shape is
pinned without any network access (AGENTS.md policy 8).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.research import (
    ExtractOutcome,
    OffWebResearchProvider,
    ResearchDocument,
    ResearchProviderError,
    SearchHit,
    WebResearchService,
    WebRouterResearchProvider,
    get_web_research_provider,
    iter_chunks,
)
from fastapi.testclient import TestClient

from tests.extraction_helpers import connect, create_product

CBAM_PAGE = """# Carbon Border Adjustment Mechanism (CBAM)

The CBAM transitional period requires importers of aluminium goods to report
embedded emissions per tonne of product.

## Reporting obligation

Declarants report total embedded emissions, including indirect emissions, for
each installation that produced the goods.
"""

ORIGIN_PAGE = """# Rules of origin — aluminium articles

A good is originating where the non-originating materials used undergo a change
in tariff classification under the product-specific rule for its heading.
"""


class FakeProvider:
    """Deterministic stand-in: no network, what you give it is what it returns."""

    name = "fake"

    def __init__(self, hits=None, documents=None, failures=(), search_error=None):
        self.hits = list(hits or [])
        self.documents = list(documents or [])
        self.failures = tuple(failures)
        self.search_error = search_error
        self.calls: list[dict] = []
        self.extract_calls: list[dict] = []

    def search(self, query, *, max_results, timeout, provider=None):
        self.calls.append(
            {"query": query, "max_results": max_results, "timeout": timeout, "provider": provider}
        )
        if self.search_error is not None:
            raise self.search_error
        return self.hits

    def extract(self, urls, *, timeout, provider=None):
        self.extract_calls.append({"urls": list(urls), "timeout": timeout, "provider": provider})
        return ExtractOutcome(
            documents=tuple(self.documents), failures=self.failures, provider=self.name
        )


def _hit(url, title, content=""):
    return SearchHit(
        url=url, title=title, description=content[:200], content=content, provider="fake"
    )


def _page(url, title, content):
    return ResearchDocument(url=url, title=title, content=content, provider="fake")


def _app_with(provider, backends=(), **overrides):
    settings = Settings(_env_file=None, **overrides)
    app = create_app(settings)
    app.state.web_research = WebResearchService(
        provider,
        upload_dir=settings.upload_dir,
        max_results=settings.web_research_max_results,
        timeout=settings.web_research_timeout_seconds,
        chunk_chars=settings.web_research_chunk_chars,
        backends=backends,
        default_provider=settings.web_research_provider,
    )
    return app


def test_off_profile_imports_no_web_router(monkeypatch):
    import backend.app.research.providers as providers_module

    monkeypatch.delitem(sys.modules, "web_router", raising=False)
    provider = get_web_research_provider(Settings(_env_file=None, web_research_profile="off"))
    assert isinstance(provider, OffWebResearchProvider)
    assert "web_router" not in sys.modules
    # The seam is the same interface the live provider implements.
    assert isinstance(provider, providers_module.WebResearchProvider)


def test_research_acquires_pages_as_evidence_never_claims():
    provider = FakeProvider(
        hits=[_hit("https://eur-lex.europa.eu/cbam", "CBAM", "snippet text")],
        documents=[_page("https://eur-lex.europa.eu/cbam", "CBAM", CBAM_PAGE)],
    )
    app = _app_with(provider)
    with TestClient(app) as client:
        product_id = create_product()
        response = client.post(
            "/api/research",
            json={
                "query": "CBAM aluminium reporting obligation",
                "product_id": product_id,
                "topic": "environmental",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["result"] == "ok"
        assert body["provider"] == "fake"
        assert body["retrieved_at"]
        assert len(body["sources"]) == 1
        source = body["sources"][0]
        assert source["url"] == "https://eur-lex.europa.eu/cbam"
        assert source["reused"] is False
        assert source["content_source"] == "extract"
        assert source["sha256"] == hashlib.sha256(CBAM_PAGE.encode("utf-8")).hexdigest()
        assert source["evidence_ids"]

        # The page is indexed for Standard RAG, tagged as external research.
        found = client.get(
            "/api/search",
            params={"q": "carbon border adjustment", "doc_type": "web_research"},
        ).json()["results"]
        assert found, "acquired research evidence was not indexed"
        assert found[0]["evidence_id"] in source["evidence_ids"]

    con = connect()
    try:
        document = con.execute(
            "SELECT id, title, doc_type, counterparty, relevance FROM documents"
        ).fetchone()
        assert document["doc_type"] == "web_research"
        assert document["counterparty"] == "eur-lex.europa.eu"
        assert document["relevance"] == "external"

        version = con.execute(
            "SELECT id, sha256, mime_type, ingest_status, original_filename, doc_received_date"
            " FROM document_versions"
        ).fetchone()
        assert version["sha256"] == hashlib.sha256(CBAM_PAGE.encode("utf-8")).hexdigest()
        assert version["mime_type"] == "text/markdown"
        assert version["ingest_status"] == "complete"
        assert version["doc_received_date"]

        stored = Path(os.environ["UPLOAD_DIR"]) / con.execute(
            "SELECT storage_key FROM document_versions"
        ).fetchone()["storage_key"]
        assert stored.read_text(encoding="utf-8") == CBAM_PAGE

        rows = con.execute(
            "SELECT text, char_start, char_end, locator, unit_hash, locator_type FROM evidence"
            " ORDER BY id"
        ).fetchall()
        assert rows
        for row in rows:
            locator = json.loads(row["locator"])
            assert row["locator_type"] == "web"
            assert locator["url"] == "https://eur-lex.europa.eu/cbam"
            assert locator["retrieved_at"]
            assert locator["provider"] == "fake"
            assert locator["topic"] == "environmental"
            assert locator["query"] == "CBAM aluminium reporting obligation"
            assert CBAM_PAGE[row["char_start"]:row["char_end"]] == row["text"]
            assert hashlib.sha256(row["text"].encode("utf-8")).hexdigest() == row["unit_hash"]

        # The autonomy boundary: research writes evidence, never decisions.
        assert con.execute("SELECT COUNT(*) AS n FROM claims").fetchone()["n"] == 0
        assert con.execute("SELECT COUNT(*) AS n FROM passport_versions").fetchone()["n"] == 0
        assert con.execute("SELECT COUNT(*) AS n FROM claim_status_history").fetchone()["n"] == 0

        run = con.execute(
            "SELECT status, provider, topic, result_count, created_documents,"
            " document_version_ids, error FROM research_runs"
        ).fetchone()
        assert run["status"] == "ok"
        assert run["provider"] == "fake"
        assert run["topic"] == "environmental"
        assert run["result_count"] == 1
        assert run["created_documents"] == 1
        assert json.loads(run["document_version_ids"]) == [version["id"]]
        assert run["error"] is None
    finally:
        con.close()


def test_identical_pages_are_reused_not_duplicated():
    provider = FakeProvider(
        hits=[_hit("https://example.org/origin", "Origin", "x")],
        documents=[_page("https://example.org/origin", "Origin", ORIGIN_PAGE)],
    )
    app = _app_with(provider)
    with TestClient(app) as client:
        create_product()
        first = client.post("/api/research", json={"query": "rules of origin"}).json()
        second = client.post("/api/research", json={"query": "rules of origin"}).json()
        assert first["sources"][0]["reused"] is False
        assert second["sources"][0]["reused"] is True
        assert second["sources"][0]["version_id"] == first["sources"][0]["version_id"]
        assert second["created_documents"] == 0
        assert second["reused_documents"] == 1
        runs = client.get("/api/research").json()["runs"]
        assert len(runs) == 2
        assert {run["status"] for run in runs} == {"ok"}

    con = connect()
    try:
        assert con.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"] == 1
        assert con.execute("SELECT COUNT(*) AS n FROM document_versions").fetchone()["n"] == 1
    finally:
        con.close()


def test_provider_failure_is_recorded_not_papered_over():
    provider = FakeProvider(search_error=ResearchProviderError("429 rate limited"))
    app = _app_with(provider)
    with TestClient(app) as client:
        response = client.post("/api/research", json={"query": "tariff schedule"})
        assert response.status_code == 200
        body = response.json()
        assert body["result"] == "provider_error"
        assert "429" in body["error"]
        assert body["sources"] == []
        assert body["created_documents"] == 0
        assert client.get("/api/documents").json()["documents"] == []

    con = connect()
    try:
        run = con.execute("SELECT status, error FROM research_runs").fetchone()
        assert run["status"] == "provider_error"
        assert "429" in run["error"]
    finally:
        con.close()


def test_off_profile_reports_provider_off_without_side_effects():
    app = create_app(Settings(_env_file=None, web_research_profile="off"))
    with TestClient(app) as client:
        response = client.post("/api/research", json={"query": "DPP requirements"})
        assert response.status_code == 200
        body = response.json()
        assert body["result"] == "provider_off"
        assert body["provider"] == "off"
        assert body["sources"] == []
        assert client.get("/api/documents").json()["documents"] == []
        listing = client.get("/api/research").json()
        assert listing["runs"][0]["status"] == "provider_off"
        assert listing["profile"] == "off"


def test_research_rejects_blank_query_and_unknown_topic():
    app = _app_with(FakeProvider())
    with TestClient(app) as client:
        assert client.post("/api/research", json={"query": "   "}).status_code == 400
        assert (
            client.post("/api/research", json={"query": "x", "topic": "sports"}).status_code
            == 400
        )
        assert client.get("/api/research").json()["runs"] == []


def test_search_snippet_is_used_when_extraction_fails():
    provider = FakeProvider(
        hits=[_hit("https://ustr.gov/usmca", "USMCA", "USMCA rules of origin for aluminium.")],
        documents=[],
        failures=[{"url": "https://ustr.gov/usmca", "error": "timeout", "kind": "timeout"}],
    )
    app = _app_with(provider)
    with TestClient(app) as client:
        body = client.post("/api/research", json={"query": "USMCA aluminium"}).json()
        assert body["result"] == "ok"
        source = body["sources"][0]
        assert source["content_source"] == "search"
        assert source["evidence_ids"]
        assert body["failures"][0]["kind"] == "timeout"


def test_chunks_keep_verbatim_offsets_and_respect_boundaries():
    content = ("Paragraph one about tariffs.\n\n" + "A" * 3000 + "\n\n" + "B" * 3000)
    chunks = iter_chunks(content, 2000)
    assert len(chunks) >= 3
    for start, end, text in chunks:
        assert content[start:end] == text
        assert len(text) <= 2000
    assert chunks[0][2].startswith("Paragraph one about tariffs.")
    assert "".join(text for _, _, text in chunks) == content


def test_webrouter_adapter_maps_the_verified_contract(monkeypatch):
    calls: list[tuple] = []

    class FakeRouter:
        def __init__(self, provider="auto"):
            calls.append(("init", provider))

        def search(self, query, **kwargs):
            calls.append(("search", query, kwargs))
            return SimpleNamespace(
                provider="nimble",
                results=[
                    SimpleNamespace(
                        url="https://example.org/a",
                        title="A",
                        description="desc a",
                        content="content a",
                    )
                ],
            )

        def extract(self, urls, **kwargs):
            calls.append(("extract", list(urls), kwargs))
            return SimpleNamespace(
                provider="nimble",
                documents=[
                    SimpleNamespace(
                        url="https://example.org/a",
                        title="A",
                        content="# A\n\nbody",
                        format="markdown",
                        published_date="2026-01-02",
                    )
                ],
                failures=[
                    SimpleNamespace(
                        url="https://example.org/b", error="not found", kind="not_found"
                    )
                ],
            )

        def close(self):
            calls.append(("close",))

    fake_module = types.ModuleType("web_router")
    fake_module.WebRouter = FakeRouter
    fake_module.WebRouterError = type("WebRouterError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "web_router", fake_module)

    provider = WebRouterResearchProvider()
    hits = provider.search("aluminium tariff", max_results=3, timeout=7.5)
    outcome = provider.extract(["https://example.org/a", "https://example.org/b"], timeout=7.5)
    # A per-call pin overrides the default backend on both legs.
    provider.search("pinned", max_results=1, timeout=2.0, provider="nimble")
    provider.extract(["https://example.org/a"], timeout=2.0, provider="nimble")
    provider.close()

    assert calls[0] == ("init", "auto")
    assert (
        "search",
        "aluminium tariff",
        {"provider": "auto", "max_results": 3, "timeout": 7.5, "data_apis": False},
    ) in calls
    assert (
        "extract",
        ["https://example.org/a", "https://example.org/b"],
        {"provider": "auto", "format": "markdown", "timeout": 7.5, "data_apis": False},
    ) in calls
    assert (
        "search",
        "pinned",
        {"provider": "nimble", "max_results": 1, "timeout": 2.0, "data_apis": False},
    ) in calls
    assert (
        "extract",
        ["https://example.org/a"],
        {"provider": "nimble", "format": "markdown", "timeout": 2.0, "data_apis": False},
    ) in calls
    assert ("close",) in calls
    assert hits == [
        SearchHit(
            url="https://example.org/a", title="A", description="desc a", content="content a",
            provider="nimble",
        )
    ]
    assert outcome.documents[0].content == "# A\n\nbody"
    assert outcome.documents[0].content_format == "markdown"
    assert outcome.failures[0]["kind"] == "not_found"


def test_webrouter_failure_degrades_to_off(monkeypatch):
    class ExplodingRouter:
        def __init__(self, provider="auto"):
            raise RuntimeError("no backend available")

    fake_module = types.ModuleType("web_router")
    fake_module.WebRouter = ExplodingRouter
    fake_module.WebRouterError = type("WebRouterError", (Exception,), {})
    monkeypatch.setitem(sys.modules, "web_router", fake_module)

    provider = get_web_research_provider(
        Settings(_env_file=None, web_research_profile="webrouter")
    )
    assert isinstance(provider, OffWebResearchProvider)


def test_pinned_provider_is_sent_on_both_legs_and_recorded():
    provider = FakeProvider(
        hits=[SearchHit("https://example.org/p", "P", "d", "c", provider="nimble")],
        documents=[ResearchDocument("https://example.org/p", "P", "body", provider="nimble")],
    )
    app = _app_with(provider, backends=("auto", "nimble", "tavily"))
    with TestClient(app) as client:
        body = client.post(
            "/api/research", json={"query": "tariff classification", "provider": "NIMBLE"}
        ).json()
        assert body["result"] == "ok"
        assert body["provider"] == "nimble"
        assert body["requested_provider"] == "nimble"
        assert provider.calls[0]["provider"] == "nimble"
        assert provider.extract_calls[0]["provider"] == "nimble"
        run = client.get("/api/research").json()["runs"][0]
        assert run["provider"] == "nimble"
        assert run["requested_provider"] == "nimble"


def test_default_pinned_provider_is_recorded_when_none_is_passed():
    provider = FakeProvider(
        hits=[SearchHit("https://example.org/d", "D", "d", "c", provider="nimble")],
        documents=[ResearchDocument("https://example.org/d", "D", "body", provider="nimble")],
    )
    app = _app_with(provider, backends=("auto", "nimble"), web_research_provider="nimble")
    with TestClient(app) as client:
        db = app.state.session_factory()
        try:
            # No per-run provider: the deployment default is the effective pin and
            # must be recorded as such, not flattened to "auto".
            result = app.state.web_research.run(db, query="rules of origin")
        finally:
            db.close()
        assert result["requested_provider"] == "nimble"
        assert result["provider"] == "nimble"
        assert provider.calls[0]["provider"] == "nimble"
        assert provider.extract_calls[0]["provider"] == "nimble"
        run = client.get("/api/research").json()["runs"][0]
        assert run["requested_provider"] == "nimble"
        assert run["provider"] == "nimble"


def test_unpinnable_provider_is_rejected_before_any_call():
    provider = FakeProvider()
    app = _app_with(provider, backends=("auto", "nimble"))
    with TestClient(app) as client:
        response = client.post(
            "/api/research", json={"query": "origin rules", "provider": "brave"}
        )
        assert response.status_code == 400
        assert "nimble" in response.json()["detail"]
        assert provider.calls == []
        assert client.get("/api/research").json()["runs"] == []


def test_selectable_backends_come_from_the_installed_package(monkeypatch):
    import web_router

    from backend.app.research import selectable_backends

    assert selectable_backends(Settings(_env_file=None, web_research_profile="off")) == ()

    # No keys configured: only ``auto`` can serve both legs (keyless tiers are
    # reachable through auto, never by name), so only auto is pinnable.
    monkeypatch.setattr(web_router, "configured_providers", lambda: ["auto", "you-mcp"])
    monkeypatch.setattr(web_router, "configured_extract_providers", lambda: ["auto", "jina"])
    assert selectable_backends(
        Settings(_env_file=None, web_research_profile="webrouter")
    ) == ("auto",)

    # A backend becomes pinnable only once its key is present on both legs.
    monkeypatch.setattr(
        web_router, "configured_providers", lambda: ["auto", "nimble", "you-mcp"]
    )
    monkeypatch.setattr(
        web_router, "configured_extract_providers", lambda: ["auto", "jina", "nimble"]
    )
    live = selectable_backends(Settings(_env_file=None, web_research_profile="webrouter"))
    assert live == ("auto", "nimble")
    # jina extracts but cannot search, so it is never offered as a research pin.
    assert "jina" not in live


def test_research_listing_exposes_backends_and_default_provider():
    app = _app_with(FakeProvider(), backends=("auto", "nimble"), web_research_provider="nimble")
    with TestClient(app) as client:
        listing = client.get("/api/research").json()
        assert listing["backends"] == ["auto", "nimble"]
        assert listing["provider"] == "nimble"


def test_answering_backend_is_recorded_not_the_adapter_name():
    # WebRouter routes across providers, so the run must name who answered
    # (jina here) instead of the adapter ("fake").
    provider = FakeProvider(
        hits=[SearchHit("https://example.org/e", "E", "d", "c", provider="jina")],
        documents=[ResearchDocument("https://example.org/e", "E", "body text", provider="jina")],
    )
    app = _app_with(provider)
    with TestClient(app) as client:
        body = client.post("/api/research", json={"query": "dpp rules"}).json()
        assert body["provider"] == "jina"
        assert body["sources"][0]["provider"] == "jina"
        run = client.get("/api/research").json()["runs"][0]
        assert run["provider"] == "jina"
        assert run["profile"] == "fake"


@pytest.mark.parametrize("max_results", [0, 500])
def test_max_results_is_clamped(max_results):
    provider = FakeProvider(hits=[_hit("https://example.org/x", "X", "x")], documents=[])
    app = _app_with(provider)
    with TestClient(app) as client:
        client.post("/api/research", json={"query": "origin", "max_results": max_results})
    assert 1 <= provider.calls[0]["max_results"] <= 20
