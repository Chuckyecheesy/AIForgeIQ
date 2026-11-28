# Spec — External Web Research (Nimbleway WebRouter)

**Status:** implemented in V0 (2026-11-28, `docs/decisions-log.md` D-027). Provider contract verified against the installed `webrouter` 0.16.0 package and its official documentation (`docs.webrouter.net`); nothing in this layer is guessed or fabricated.

## Purpose and boundary

`WebResearchService` acquires **external evidence** — trade regulations, country rules of origin, tariff and customs guidance, environmental rules (e.g. CBAM), Digital Product Passport requirements — and stores each page with the same provenance guarantees as the operator's own corpus.

It is an evidence-acquisition layer, **not a determination engine**. Unchanged from `specs/overview.md` / `specs/requirements.md`:

- No rules-of-origin or regional-value-content calculation, no HTS classification determination, no duty computation, no certificate generation/filing, no customs or broker integration.
- No autonomous action of any kind: research **never** creates, edits, approves, rejects or verifies a claim, and never touches a passport version. It writes evidence and an audit record only (policy 6/7, AT-016).
- Research sources are internal. They appear in the operator surface only and are never part of the public passport URL space.

The human path after a research run is unchanged from the manual-entry path: read the evidence → enter a claim by hand citing the evidence unit (`POST /api/claims` with `evidence_id`) → approve → publish.

## Architecture

```
POST /api/research
   └─ WebResearchService.run()
        ├─ provider.search(query, max_results, timeout)      # WebRouter.search
        ├─ provider.extract(urls, timeout)                   # WebRouter.extract (markdown)
        └─ persist: documents + document_versions + evidence  (doc_type="web_research")
                     + one research_runs audit row
```

| Module | Responsibility |
| --- | --- |
| `backend/app/research/providers.py` | Provider seam: `WebResearchProvider` protocol, `WebRouterResearchProvider` (live), `OffWebResearchProvider` (no client, no network), `get_web_research_provider(settings)` |
| `backend/app/research/service.py` | Deterministic orchestration, chunking, persistence, dedupe, audit row, retrieval index units |
| `backend/app/api/routes/research.py` | `POST /api/research`, `GET /api/research` (thin routes) |
| `backend/app/models.py:ResearchRun` | Audit row per run (`research_runs`) |

## Verified provider contract

Only these surfaces are used (checked against `webrouter` 0.16.0):

- `WebRouter(provider="auto")` — routes across providers whose keys are present, then the keyless tiers.
- `search(query, *, max_results, timeout, data_apis=False)` → `response.provider`, `response.results[].{url, title, description, content}`.
- `extract(urls, *, format="markdown", timeout, data_apis=False)` → `response.documents[].{url, title, content, format, published_date}`, `response.failures[].{url, error, kind}`.
- Failures surface as `WebRouterError` subclasses; the adapter maps them to `ResearchProviderError`.

`data_apis=False` is passed deliberately: the research layer acquires **web pages**, not vendor data APIs.

## Profiles and degradation

| `WEB_RESEARCH_PROFILE` | Behaviour |
| --- | --- |
| `off` (default) | `OffWebResearchProvider`: `web_router` is **never imported**, no HTTP client is constructed, no remote call is attempted. `POST /api/research` returns `result="provider_off"`. |
| `webrouter` | Live adapter. If the package is missing or `WebRouter` cannot be constructed, the factory logs a warning and returns the off provider — the API never fails to boot because of research. |

Per-run degradation inside `webrouter`:

- **Extract fails, search succeeded** → the search snippet/`content` per result is used (`content_source="search"`), the failure is listed in `failures`; nothing is invented.
- **Search fails** → `result="provider_error"`, the error text is recorded on the run, zero documents.
- **No results** → `result="no_results"`.
- **Empty page text** → that URL is listed in `skipped`, not stored as a phantom document.

## Persistence and provenance

Each acquired page becomes an ordinary corpus record, so every existing mechanism (retrieval, evidence inspection, claim entry, privacy rules) applies without a parallel store:

- `documents`: `doc_type="web_research"`, `title` = page title, `counterparty` = host, `relevance="external"`.
- `document_versions`: `version_no=1`, `sha256` = SHA-256 of the fetched bytes (the global unique constraint makes re-acquisition of identical content a no-op), `mime_type` = `text/markdown`, `ingest_status="complete"`, `storage_key="research/<version_id>_<host>.md"`, `doc_received_date` = retrieval date.
- `evidence` (one per chunk): `locator_type="web"`, verbatim `text`, `char_start`/`char_end` offsets into the stored page, `unit_hash` = SHA-256 of the unit text, and a locator carrying `url`, `host`, `title`, `retrieved_at`, `provider`, `topic`, `query`, `content_format`, `content_sha256`, `chunk`.

**Chunking is verbatim.** `iter_chunks()` cuts at paragraph boundaries where possible, never re-writes text, and `content[char_start:char_end] == text` always holds (test-asserted). Units respect `WEB_RESEARCH_CHUNK_CHARS` (default 4000).

**Dedupe.** Identical content already ingested (same `sha256`) is reused: `reused=true`, the existing `document_id`/`version_id`/`evidence_ids` are returned, and nothing is duplicated.

**Indexing.** Newly acquired units are added to the BM25 and Chroma indexes under the same lock the ingestion worker uses, with the same metadata shape, so `GET /api/search?doc_type=web_research` retrieves them through Standard RAG.

## API

`POST /api/research` — internal operator endpoint (never public):

```jsonc
// request
{ "query": "CBAM embedded emissions aluminium", "product_id": 1, "topic": "environmental", "max_results": 5 }
// response (success)
{ "result": "ok", "research_run_id": 3, "query": "…", "topic": "environmental",
  "profile": "webrouter", "provider": "nimble", "retrieved_at": "2026-11-28T12:00:00+00:00",
  "sources": [ { "url": "https://…", "title": "…", "host": "…", "provider": "nimble",
                 "published_date": null, "content_format": "markdown", "content_source": "extract",
                 "sha256": "…", "document_id": 12, "version_id": 12, "evidence_ids": [88, 89],
                 "unit_count": 2, "retrieved_at": "…", "reused": false } ],
  "failures": [ { "url": "…", "error": "…", "kind": "timeout" } ],
  "skipped": [], "created_documents": 1, "reused_documents": 0 }
// degraded / failure responses keep the same envelope
{ "result": "provider_off" | "no_results" | "provider_error", "error": "…", "sources": [], … }
```

`topic` ∈ `origin | tariff | environmental | dpp | other` (labels provenance only; the query is never rewritten). `max_results` is clamped to `1..20`. Blank query or unknown topic → `400 {detail}`.

`GET /api/research?product_id=&topic=` — run history (status, provider, counts, acquired version ids, error) plus `topics` and the active `profile`.

## Configuration

| Var | Default | Meaning |
| --- | --- | --- |
| `WEB_RESEARCH_PROFILE` | `off` | `off` \| `webrouter` |
| `WEB_RESEARCH_MAX_RESULTS` | `5` | Default result count (clamped 1–20) |
| `WEB_RESEARCH_TIMEOUT_SECONDS` | `20` | Per-call timeout passed to WebRouter |
| `WEB_RESEARCH_CHUNK_CHARS` | `4000` | Evidence unit size for acquired pages |
| `NIMBLE_API_KEY` | unset | Read **by the `webrouter` package itself**, never by this app or its settings. Optional: WebRouter's base install searches and extracts on its keyless tiers. Never logged, never committed. |

## Tests (`tests/test_web_research.py`, offline, deterministic)

`test_off_profile_imports_no_web_router`, `test_research_acquires_pages_as_evidence_never_claims` (provenance, storage, indexing, zero claims/passports), `test_identical_pages_are_reused_not_duplicated`, `test_provider_failure_is_recorded_not_papered_over`, `test_off_profile_reports_provider_off_without_side_effects`, `test_research_rejects_blank_query_and_unknown_topic`, `test_search_snippet_is_used_when_extraction_fails`, `test_chunks_keep_verbatim_offsets_and_respect_boundaries`, `test_webrouter_adapter_maps_the_verified_contract` (fake `web_router` module: call kwargs `max_results`/`timeout`/`data_apis=False`, `format="markdown"`, response mapping, failure mapping), `test_webrouter_failure_degrades_to_off`, `test_max_results_is_clamped`.
