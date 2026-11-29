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

## Backend selection (deterministic provenance)

With `auto`, WebRouter walks its benchmark order and falls back to whichever keyless tier answers, so two identical runs can legitimately be served by different backends (observed live: Jina on one run, Nimble on the next). The layer therefore separates the two facts:

- **`requested_provider`** — what the run asked for: the per-run `provider` override if given, otherwise `WEB_RESEARCH_PROVIDER` (so a configured default is recorded even when a caller passes nothing), and `auto` only when that is the actual default.
- **`provider`** — who actually answered, taken from the response.

Pinning the backend (env `WEB_RESEARCH_PROVIDER` or the per-run `provider` field) makes those two equal and the run reproducible.

The selectable set is **derived from the installed package, never hardcoded**, and a pin must satisfy two conditions:

1. **Both legs.** `available_providers() ∩ available_extract_providers()` — a search-only backend (e.g. `brave`) would fail its own fetch step, and an extract-only backend (e.g. `jina`) cannot search at all.
2. **Configured.** `configured_providers()` ∩ `configured_extract_providers()` — naming a backend WebRouter holds no key for raises `ConfigurationError` ("No API key for provider 'nimble'"). WebRouter's **keyless tiers are reachable only through `auto`**, never by name, so offering an unconfigured backend in a picker would be a trap.

`auto` is always offered; it is the only route to the keyless backends. On a machine with no provider keys the list is therefore just `['auto']`, and once `NIMBLE_API_KEY` is present it becomes `['auto', 'nimble']` (verified live). Under the off profile the list is empty and nothing can be pinned. A provider outside the list is rejected with `400` **before** any call is made, and an env pin that has no usable credentials logs a startup warning naming the selectable set.

Live behaviour observed on `webrouter` 0.16.0 (no keys): `auto` runs answered by `nimble` and by `jina` on different runs (which is exactly why the pin exists), while a run pinned to the unconfigured `nimble` failed with `provider_error` recording `requested_provider="nimble"`, `provider="webrouter"`, zero sources and the exact `NIMBLE_API_KEY` remedy — no fabricated result.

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
{ "query": "CBAM embedded emissions aluminium", "product_id": 1, "topic": "environmental",
  "max_results": 5, "provider": "nimble" }   // provider omitted → WEB_RESEARCH_PROVIDER
// response (success)
{ "result": "ok", "research_run_id": 3, "query": "…", "topic": "environmental",
  "profile": "webrouter", "provider": "nimble", "requested_provider": "nimble",
  "retrieved_at": "2026-11-28T12:00:00+00:00",
  "sources": [ { "url": "https://…", "title": "…", "host": "…", "provider": "nimble",
                 "published_date": null, "content_format": "markdown", "content_source": "extract",
                 "sha256": "…", "document_id": 12, "version_id": 12, "evidence_ids": [88, 89],
                 "unit_count": 2, "retrieved_at": "…", "reused": false } ],
  "failures": [ { "url": "…", "error": "…", "kind": "timeout" } ],
  "skipped": [], "created_documents": 1, "reused_documents": 0 }
// degraded / failure responses keep the same envelope
{ "result": "provider_off" | "no_results" | "provider_error", "error": "…", "sources": [], … }
```

`topic` ∈ `origin | tariff | environmental | dpp | other` (labels provenance only; the query is never rewritten). `max_results` is clamped to `1..20`. `provider` pins the backend for this run (case-insensitive slug from the listing's `backends`). Blank query, unknown topic, or an unpinnable provider → `400 {detail}`.

`GET /api/research?product_id=&topic=` — run history (status, `provider` that answered, `requested_provider`, counts, acquired version ids, error) plus `topics`, the active `profile`, the default `provider` and the selectable `backends`.

## Configuration

| Var | Default | Meaning |
| --- | --- | --- |
| `WEB_RESEARCH_PROFILE` | `off` | `off` \| `webrouter` |
| `WEB_RESEARCH_PROVIDER` | `auto` | Default backend for a run; pin a configured slug so `provider` is reproducible. A pin with no key fails loudly (ApiError → `provider_error`), it does not silently fall back |
| `WEB_RESEARCH_MAX_RESULTS` | `5` | Default result count (clamped 1–20) |
| `WEB_RESEARCH_TIMEOUT_SECONDS` | `20` | Per-call timeout passed to WebRouter |
| `WEB_RESEARCH_CHUNK_CHARS` | `4000` | Evidence unit size for acquired pages |
| `NIMBLE_API_KEY` | unset | Read **by the `webrouter` package itself**, never by this app or its settings, and **from the process environment only** (the package never reads `.env`). Optional: WebRouter's base install searches and extracts on its keyless tiers; pinning `nimble` requires it. Never logged, never committed. |

**Provider keys come from the process environment, not `.env`.** `Settings` reads `.env` for the `WEB_RESEARCH_*` switches, but the `webrouter` package reads only `os.environ` — its own `ConfigurationError` says so, and `constants_dotenv.py` only *warns* that an unread `.env` holds the key. A `NIMBLE_API_KEY` line in `.env` therefore reaches the router only when the process was started with that file loaded:

```bash
set -a; . ./.env; set +a; scripts/dev.sh          # or:
uv run --project backend --env-file .env uvicorn backend.app.main:app --app-dir . --port 8000
```

`auto` needs no key at all; the key exists to make the pin reproducible.

**Live verification (2026-11-29, `WEB_RESEARCH_PROFILE=webrouter`, `NIMBLE_API_KEY` exported):** `GET /api/research` reported `profile="webrouter"`, `backends=['auto','nimble']`; `POST /api/research` for *"CBAM embedded emissions aluminium importer obligations"* (`topic="environmental"`, `max_results=3`, provider omitted → `auto`) returned `result="ok"`, answered by **`nimble`**, `created_documents=3`, 0 failures, 0 skipped — `www.cbamjournal.com` (21 units), `akivastratiq.com` (4), `www.envify.ai` (3), all via `content_source="extract"`, every page stored under `research/` with `sha256` of the fetched bytes, 28 evidence units, and `claims = passport_versions = 0`. The first attempt against the stale `data/db.sqlite` failed with `no such column: document_versions.original_filename` — a pre-existing schema drift in that dev database (`create_all` does not migrate), unrelated to the research layer; the verification therefore ran on a fresh scratch database.

## Operator UI — `/research` (D-028)

`frontend/app/research/page.tsx` is the operator panel over these endpoints; the endpoints stay the only surface (the page holds no rules of its own):

- **Run form:** query, topic (from the listing), backend (from `backends`, defaulting to the active `WEB_RESEARCH_PROVIDER`; `auto` is labelled as WebRouter order), max results (1–20). The run posts `product_id` = the demo product so acquired evidence is scoped like the corpus.
- **Result:** status badge (`ok | no_results | provider_off | provider_error`), the backend that answered with `(requested …)` when it differs from the pin, run id and retrieval timestamp, and a plain-language note per status — including "nothing was invented in its place" for a provider failure.
- **Source cards:** title linking to the URL, host, retrieval timestamp, `content_source` + format, evidence-unit count, document/version ids, truncated content SHA-256 (full value in the link title), evidence ids, and a `reused` badge for identical content already ingested.
- **Failures / skips:** per-URL fetch failures and empty pages are listed, never hidden.
- **Recent runs table:** query, topic, status, `provider` (with requested when different), source counts, timestamp — the audit trail an operator needs to know what was fetched and by whom.

The panel states the boundary in the page itself: research never creates or approves a claim; the operator reads the source and enters a claim by hand against the evidence unit. It is internal-operator UI only and is not linked from the public passport.

## From source to claim (D-029)

`POST /api/research/sources/{evidence_id}/claims` turns a source into a draft claim that **cites that evidence unit**:

- It resolves the unit, requires it to belong to a `web_research` document with a `web` locator (otherwise `409` — an internal document's passage is cited from its own claim flow, not from here), then delegates to the deterministic `review.manual_entry` path. The claim lands as `needs_review`; approval remains human-only.
- `extraction_meta` gains `source_class="external_research"` plus `source_url`, `source_host`, `source_retrieved_at` and `source_sha256`, so the review queue can tell external context from internal evidence without a second table.
- The value is supplied by the operator, never derived from the page: the layer brings provenance, not product facts (policy 6).
- **The citation is the passage read (D-030).** Each source in the `POST /api/research` response carries `evidence_units: [{id, chunk, snippet, char_start, char_end}]` where `snippet` is the stored unit's opening (whitespace-normalised, 160 chars, `…` when longer, never paraphrased). The panel's passage picker posts the chosen `id`; it starts with no selection and refuses to submit until one is chosen, so a claim can no longer default to the document's first chunk. The endpoint itself has always accepted any evidence id; the change removes the client-side `evidence_ids[0]` shortcut that made the citation wrong.

The review surface shows the citation back to the reviewer: `GET /api/products/{id}/claims` carries `evidence_previews` (cited unit id, verbatim opening snippet, `host`, `url`, `doc_type`, `external_research`), and `/evidence` renders the host and snippet next to each research-sourced claim (D-031).

## Publish-gate boundary (D-029)

A regulation can be cited as context; it cannot stand in for the manufacturer's own evidence. `review.publish_passport` therefore evaluates each block independently:

1. the block needs ≥1 verified claim (unchanged), and
2. **not all** of those verified claims may be external-only, where a claim is external-only when it cites at least one evidence unit and **every** cited unit comes from a `web_research` document (`review.external_only_claim_ids`).

A claim with no evidence link at all is an operator assertion, not external research, and behaves exactly as before. Failure reads `publish gate: block <Name> is supported only by external research; link at least one verified claim to an internal document`, so the operator knows what to attach. The check is per block: supplying an internal claim for Identity moves the refusal to Materials, it does not pass the gate.

## Tests (`tests/test_web_research.py`, offline, deterministic)

`test_off_profile_imports_no_web_router`, `test_research_acquires_pages_as_evidence_never_claims` (provenance, storage, indexing, zero claims/passports), `test_identical_pages_are_reused_not_duplicated`, `test_provider_failure_is_recorded_not_papered_over`, `test_off_profile_reports_provider_off_without_side_effects`, `test_research_rejects_blank_query_and_unknown_topic`, `test_search_snippet_is_used_when_extraction_fails`, `test_chunks_keep_verbatim_offsets_and_respect_boundaries`, `test_webrouter_adapter_maps_the_verified_contract` (fake `web_router` module: call kwargs `provider`/`max_results`/`timeout`/`data_apis=False`, `format="markdown"`, response mapping, failure mapping, per-call pin override), `test_webrouter_failure_degrades_to_off`, `test_max_results_is_clamped`, `test_answering_backend_is_recorded_not_the_adapter_name`, `test_pinned_provider_is_sent_on_both_legs_and_recorded`, `test_unpinnable_provider_is_rejected_before_any_call`, `test_selectable_backends_come_from_the_installed_package` (off → empty; no configured key → only `auto`; configured `nimble` on both legs → offered; extract-only `jina` never offered), `test_research_listing_exposes_backends_and_default_provider`, `test_default_pinned_provider_is_recorded_when_none_is_passed` (deployment default reaches both legs and the recorded `requested_provider`, with no per-run argument), `test_research_source_creates_a_draft_claim_citing_that_evidence_unit` (201, `needs_review`, evidence link `supports`/`operator`, source metadata, still zero verified claims), `test_research_claim_rejects_evidence_that_is_not_external_research` (409 for an internal unit, 404 for an unknown one), `test_publish_gate_refuses_a_block_supported_only_by_external_research` (all four blocks external → 400 naming Identity; after an internal Identity claim the refusal moves to Materials; no passport row written), `test_publish_gate_allows_a_block_backed_by_an_internal_document` (publish `201`, version 1), `test_source_payload_exposes_one_snippet_per_evidence_unit` (one `evidence_units` entry per unit, snippets are the stored passage's own opening), `test_claim_cites_the_selected_evidence_unit_not_the_first_chunk` (creating the claim for the second unit links that unit only), `test_gate_report_counts_uncited_assertions_separately_from_internal_evidence` (a verified claim with no evidence link reports `internal: 0, uncited: 1`; only a cited internal document raises `internal`), `test_completeness_shows_which_blocks_would_fail_the_publish_gate` (empty product → every block `no verified claim`; all-external → every block `supported only by external research`; one internal claim clears Identity and the gate still refuses the next block, matching the report).
