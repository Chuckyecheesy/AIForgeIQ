# AIForgeIQ — WebRouter Web Research Integration Plan

**Date:** 2026-11-28 · **Status:** implementation-ready (owner-confirmed decisions below)
**Workstream branch:** `feat/webrouter-web-research` (owner-confirmed)
**Companion plans:** `.kilo/plans/1795833626060-aiforgeiq-v0-spec-and-build-plan.md` (master phase plan; amended in place by T3) · `.kilo/plans/1795839299956-standard-rag-default-refactor-plan.md` (sibling workstream — see §2 WIP rule)
**Deadline:** hard cutoff Sun 2026-11-29 12:00 (`specs/testing-and-acceptance.md`). Doc amendments (T1–T5) run first; they are small and unblock correctly-shaped code.

---

## 1. Verified WebRouter findings (evidence-backed; write into `docs/webrouter-capability-audit.md` in T1)

**Identity (owner-confirmed):** `github.com/Nimbleway/webrouter` / PyPI `webrouter` (import `web_router`), Apache-2.0, docs at docs.webrouter.net. Current release **0.16.0** (2026-11-26), Python ≥3.11. **Pin exactly `webrouter==0.16.0`** — the project declares "developer preview: the API may change before 1.0", so exact pin + adapter isolation (§4) is mandatory.

The 12 questions from the brief, answered from actual README/pyproject/docs (source: repo README, `pyproject.toml`, docs `/quickstart`, `/search`, `/extract`; none invented):

1. **Problem solved:** one typed interface in front of ~2 dozen web APIs (Tavily, Exa, Brave, Perplexity, Firecrawl, Nimble, Jina…); switching provider is one argument; failing provider falls back to the next; agent code never changes. No telemetry; runs in-process; each key sent only to its own provider.
2. **Architecture:** Python library (pydantic models, httpx calls, per-provider SDKs only for Nimble/Tavily). `auto` routing orders providers by committed benchmark results, then free tiers; `response.provider` always names who answered. Not a service — nothing to deploy.
3. **Retrieval methods used here:** `search` (query → ranked web results) and `extract` (URLs → page contents). That's the whole V0 surface (rationale in D-013: `answer`/`research` return LLM-written prose, not verbatim passages → cannot be evidence units under the verbatim-evidence rule; `live_data`/browser/`call_data_api` out of scope).
4. **Search/crawl/scrape/extract support:** search + extraction of already-known URLs. **No crawling, no pagination, no site-spidering primitive** — multi-page means passing more URLs. Confirmed limitation.
5. **Relevance determination:** WebRouter does **NOT** judge topical relevance to our product. It returns backend-ranked results (`result.url, .title, .description` ≤~500 chars, `.content` = fullest text). Choosing which pages are *relevant to a DPP field* is entirely our deterministic logic (§4.3) — recorded explicitly so no one assumes WebRouter "finds relevant pages".
6. **Multiple URLs/domains:** `extract` takes one or many URLs (single-URL backends are fanned out; batch order preserved). `search` supports `include_domains`/`exclude_domains` (per-backend refusal rules).
7. **Pagination/linked pages:** none (see 4). Follow-on pages are additional URLs we choose.
8. **Output format:** typed pydantic. search: `results[]` (+provider, urls, cost_usd, elapsed_s). extract: `documents[]` (`url, title, content, format, warnings`), `failures[]` (`url, error, kind ∈ target|upstream|timeout, status_code`), `provider`, `raw` payloads. Errors raise (never silent): `UnsupportedParameterError` (option not honored), `UnsupportedFormatError`, `ExtractFailedError` (all-URL failure), `DeadlineExceededError`, `InvalidParameterError`.
9. **URL/source metadata preservation:** yes — every result/document/failure carries source URL; responses carry proving provider, cost, elapsed. We persist these into `documents.research_meta` (§4.4).
10. **Dependencies/runtime:** core deps `pydantic≥2, httpx≥0.27, nimble-python, tavily-python, typing-extensions` (httpx/pydantic already in AIForgeIQ's stack; **no extras** — no browser/mcp/langchain/aws/evals → satisfies "minimal dependencies"). Search+extract have keyless tiers. `timeout=`/`Budget(max_cost_usd, time_limit_s)` caps per call.
11. **Programmatic invocation:** `from web_router import WebRouter` (sync) / `AsyncWebRouter`; context-manager; per-call `provider=`; CLI (`webrouter search …` → JSON); MCP server; LangChain/Anthropic/OpenAI tool integrations (we use the plain library only).
12. **Limitations:** developer-preview API; no relevance ranking (5); no crawling (4,7); page-junk detection is only per-URL failure/warning kinds (error status, bot challenge, login wall — useful: these already flag unusable pages); some backends refuse certain options (handled); JS-only pages need the `browser`/`obscura` extra (out of scope; such pages surface as live failures → labeled, not forged).

**Confirmed vs proposed:** everything above is confirmed from the repo/docs at 0.16.0. WebRouter marketing pages mention more (smart routing, data-driven router) — none of it is required by this integration and none may appear in our code/claims as a capability.

---

## 2. Verified repo premise (read first)

- Repo is Phase-0 docs only. Commits: `9c86dd4` (Phase 0 docs), `6a578c9` (testing-and-acceptance). **No `backend/`, `frontend/`, `seed/`, `tests/` exists yet.** "Integration" = spec amendments (source of truth) + a module designed against the specs, wired when the P1 skeleton lands.
- **Sibling WIP (do not touch):** working tree holds uncommitted `specs/rag-pipeline.md` (the Standard-RAG T1 rewrite) + untracked `.kilo/plans/1795839299956-*.md` from the RAG workstream. **Never `git add` or commit those files on this branch.** If in doubt, `git add` only named files listed in each task.
- **Prerequisite for T6+ (code):** P1 skeleton (`backend/` uv package, SQLAlchemy models, env pattern, pytest infra) has landed on main; if it hasn't by the time T1–T5 + T6-design are done, ask the owner/coordinator rather than forking a private skeleton. T1–T5 (docs) proceed immediately.
- Naming (binding, D-002): manufacturer = **Avonbrook Precision Works (Example) Inc.** — the brief-role prompt's "AMB Manufacturing" phrasing is retired; product stays **AMB-230**.

## 3. Owner-confirmed decisions (2026-11-28, this session)

1. **Adopt Nimbleway WebRouter** as the external web-research channel (identity confirmed by owner).
2. **Auto-ingest:** successfully retrieved pages become webpage-type `document_versions` (sha256-deduped, attributed) and feed the normal extraction→evidence→claims→human-review pipeline. Human approval gate and decision rules unchanged.
3. **Live-primary with labeled fallback (owner's custom ladder, verbatim intent):**
   - `WEB_PROFILE=webrouter` — live retrieval via the real WebRouter, **primary**; prefer manufacturer-controlled pages and technical documentation; on retrieval failure (network error, unavailable provider, timeout, unsuccessful extraction) fall back to **deterministic mock fixtures**; fallback results are **clearly labeled DEMO DATA** and **never represented as verified real-world evidence**.
   - `WEB_PROFILE=mock` — always deterministic fixtures (DEMO DATA).
   - `WEB_PROFILE=off` — web research disabled cleanly (endpoint returns `provider_off` parity payload; no client, no call).
   - **No silent mixing:** every page/report row carries `retrieval_mode ∈ {live, mock}` (+ `is_demo_data`) and `source_provenance` (url, title, provider, timestamps) in API responses.
   - **Honest zeros:** an irrelevant-but-successfully-retrieved live result set is reported as zero relevant pages — it is **never** auto-replaced with mock data. Fallback engages only on retrieval *failure*, not absence of relevance.
   - **Unset `WEB_PROFILE` ⇒ `mock`** (deterministic, zero network — mirrors LLM profile defaults and the no-network CI policy; the live profile is an explicit opt-in in `.env`).
   - **Fallback fidelity rule:** fixture fallback exists only for known demo sources (seed mock-site manufacturer pages + third-party web fixtures). A live URL with no fixture is reported `failed` with its WebRouter error — we never fabricate content for unknown URLs (evidence-provenance policy #6).
4. **Branch:** `feat/webrouter-web-research`.
5. **Architecture constraint (owner):** live and mock behind the same interface + normalized output schema; WebRouter implementation modular and replaceable; retrieval mode + provenance surfaced in API responses.

## 4. Target architecture

### 4.1 Provider JSI (mirrors `LLMProvider`/`JevProvider` pattern from `specs/architecture.md`)

```
POST /api/products/{id}/research  (internal operator endpoint; never in public passport URL space)
  → ResearchService.run(product, topics|query)
    1. topic templates (deterministic, per DPP info areas:
       materials | specifications | manufacturing process | manufacturer info |
       sustainability | certifications | technical documentation)
    2. search(topic query, include_domains=MANUFACTURER_WEB_DOMAINS first pass,
              open-domain second pass; max_results/Web caps)
    3. deterministic relevance screen (our code, not WebRouter's):
       http(s)-only, no binary/PDF URLs (V0 → status skipped_unsupported),
       URL dedupe, snippet/entity screen, manufacturer-domain ranking first,
       hard caps (WEB_SEARCH_MAX_RESULTS=5/topic, WEB_RESEARCH_MAX_PAGES=8)
    4. extract(chosen URLs, format="markdown", timeout, Budget cap)
    5. per-URL outcome + fallback rule (§3.3):
       live_fetched | fallback_fixture (labeled DEMO DATA) | failed (WebRouter error kept)
       | already_ingested (same bytes) | needs_confirmation (changed bytes → change_events, human confirms)
    6. ingest fetched pages → documents/document_versions (queued like uploads)
    7. structured research report (incl. retrieval_mode labels + provider/cost/elapsed/retrieved_at)
  → WebResearchProvider JSI:  webrouter (live, lazy init, pinned 0.16.0)
                             | mock (fixtures, no network)
                             | off/unset⇒mock semantics per §3.3
```

- WebRouter responses are mapped into **our own pydantic models** (`webresearch/models.py`: `ResearchSearchResult`, `ResearchPage`, `ResearchReport`, page outcome records) at the provider boundary — backend code never imports `web_router` types. Developer-preview churn is quarantined in the adapter; mock produces the same models directly. WebRouter exceptions (`UnsupportedParameterError`, `ExtractFailedError`, `DeadlineExceededError`, …) are translated into typed internal errors → per-URL failure records; LiveRouter is lazily constructed, one shared instance per process, `with WebRouter()` lifecycle respected, per-call `timeout=`.
- Module layout (follows sibling plan's convention): `backend/app/providers/web.py` (provider JSI + WebRouter adapter + Mock provider + profile resolution) · `backend/app/services/webresearch/{service.py,models.py,ingest.py}` · `backend/app/api/routes/research.py`.

### 4.2 Env & config (add to `.env.example` with names only; extend AGENTS.md env list)

`WEB_PROFILE=webrouter|mock|off` (unset ⇒ mock, test-asserted) · `WEB_SEARCH_MAX_RESULTS=5` · `WEB_RESEARCH_MAX_PAGES=8` · `WEB_RESEARCH_TIMEOUT_S=30` · `WEB_RESEARCH_MAX_COST_USD=0.50` (Budget cap for live runs) · `MANUFACTURER_WEB_DOMAINS=` (comma-separated; demo: the mock-site host; drives publisher_class + include_domains + ranking) · optional provider keys the owner may hold, names only, each sent only to its own provider (from WebRouter's own `.env.example`: `TAVILY_API_KEY`, `NIMBLE_API_KEY`, `EXA_API_KEY`, `FIRECRAWL_API_KEY`, `LINKUP_API_KEY`, `JINA_API_KEY`, `BRAVE_API_KEY`, …). Secrets never committed.

### 4.3 Source attribution & honest labeling (schema amendments — minimal, migration-friendly)

`documents` gains 4 nullable columns (no new tables in V0):
- `source_url` (canonical URL; logical-identity key for web pages: normalized(title)+doc_type=`webpage`+counterparty=domain, same rules as uploads),
- `publisher_class` ∈ `manufacturer | third_party` (from domain match vs `MANUFACTURER_WEB_DOMAINS`),
- `retrieval_mode` ∈ `live | mock` (`null` for uploaded docs), `is_demo_data` bool (their demo-labeled statement),

plus `research_meta` JSON: `{provider, cost_usd, cost_source, elapsed_s, retrieved_at, warnings, topic, query}`. Immutability rules (`document_versions/evidence` insert-only) unchanged: fetched content bytes (markdown) are stored under `UPLOAD_DIR` like any upload; sha256 dedupe applies (⇒ `already_ingested`); changed page content ⇒ `needs_confirmation` → `change_events` (human confirms; existing change-agent flow applies to web sources too). Evidence locator_type=`url` already exists in the schema. Claims from `is_demo_data` sources: authorizations and status rules are unchanged (human trait remains the authority), but the flag rides along in claim evidence provenance and is **displayed** (review center + passport Source & Gap X-Ray per-source entry) so demo-data can never masquerade as real-world evidence; test-asserted.

### 4.4 API additions (spec'd in `api-specification.md`)

- `POST /api/products/{product_id}/research` `{topics?: [materials|specifications|…], query?: str|null}` → synchronous run (Budget/time-capped; single-operator V0) returning the report; `WEB_PROFILE=off` → `{profile:"off", result:"provider_off", pages:[]}`. Synchronous is acceptable because retrieval is the response; downstream extraction remains pollable background per D-008.
- Report rows carry `retrieval_mode`, `is_demo_data`, `publisher_class`, source provenance (url/title/provider/timestamps), per-URL failure reasons, page→document/version ids.
- `GET /api/dashboard` `provider_status` gains `web: "webrouter|mock|off"` (+ fallback-engaged note). Public passport URL space untouched (AT-015 isolation unaffected — public web sources appear only through the existing allow-list projection).

## 5. Task list (ordered; commit at each checkpoint; only ever `git add` named files — never the sibling WIP)

- **T0 — Branch:** `git checkout -b feat/webrouter-web-research` from `main` (working tree carries sibling WIP along — leave it uncommitted; do not stage `specs/rag-pipeline.md` or `.kilo/plans/1795839299956-*`). If the main workstream finishes first, rebase onto it.
- **T1 — `docs/webrouter-capability-audit.md`:** the 12 findings of §1, verbatim-verified against `webrouter==0.16.0` with source links (README/pyproject/docs pages + repo paths), explicit confirmed-vs-proposed separation, the "no relevance ranking / no crawling" caveats, and the pin rationale. Follows the repo's audit-doc evidence style.
- **T2 — Spec amendments (surgical):**
  - `specs/architecture.md`: add WebResearchProvider JSI to the provider list + components note; add research to the data-flow diagram + degraded-ladder line (webrouter live ⇒ mock fallback ⇒ off); note the webresearch module layout.
  - `specs/requirements.md`: add **R17** (web research: topic workflow, auto-ingest, attribution/labeling, honest-zeros rule, no-network tests, internal-only endpoint; owner's §3.3 ladder verbatim-embedded).
  - `specs/api-specification.md`: research endpoint + report schema + `provider_status.web`; mark the endpoint internal; no public-surface change.
  - `specs/document-ingestion.md`: research-fetched webpage ingestion (bytes=extracted markdown, storage/sha256/attribution/failure semantics; the existing httpx mock-site parser path is unchanged).
  - `specs/database-schema.md`: the 4 `documents` columns + invariants unchanged (insert-only etc.); note `is_demo_data` display invariant.
  - `specs/overview.md`: scope line gains external web research; optional demo beat 1.5; degraded beat wording gains WEB profiles.
  - `specs/frontend-specification.md`: Knowledge Workspace research panel (topic picker, run report with live/DEMO DATA badges, manufacturer/third-party labels, failure list) — marked optional/cut-first.
  - `specs/testing-and-acceptance.md`: new suites (§6); rehearsal matrix gains a `WEB_PROFILE=webrouter` run (live or fallback) + a `WEB_PROFILE=mock` determinism run.
  - `specs/v1/production-architecture.md`: no edit beyond (optional) noting scheduled re-fetch/change-detection for web sources as a V1 idea.
- **T3 — Amend master plan** `.kilo/plans/1795833626060-*.md`: Phase 2 gains "web research provider + service (mock-live parity)"; Part D vocabulary gains **Web research run**, **Publisher class**, **Retrieval mode** (+ DEMO DATA label rule); Part F cut order: research endpoint+UI cut immediately after `/api/ask` (the vertical slice and passport flow never depend on it); Phase 7 rehearsal additions.
- **T4 — Amend `AGENTS.md`:** env-var list extended (§4.2); vocabulary entry: the external web-research subsystem is **WebRouter** (Nimbleway `webrouter` lib, pinned); hard rules added: "Mock fallback data must be labeled DEMO DATA and never presented as real-world evidence" and "`WEB_PROFILE` unset ⇒ mock; no WebRouter HTTP client is ever constructed under `off`".
- **T5 — `docs/decisions-log.md`:**
  - **D-013 — Adopt WebRouter for external web research.** Live-first via Nimbleway `webrouter==0.16.0` (pinned; developer preview) behind a WebResearchProvider JSI; only search+extract used (answer/research methods excluded: LLM prose cannot be verbatim evidence — policy #6); relevance is our deterministic screening, never WebRouter's; minimal deps (core extra-less install).
  - **D-014 — Web source attribution & fallback honesty.** Columns/metadata per §4.3; retrieval_mode/is_demo_data labels end-to-end; fallback only on retrieval failure, only for known demo fixtures, never for arbitrary URLs; honest zeros; unset⇒mock no-init guard. Owner-confirmed ladder recorded.
- **CP-A checkpoint (docs):** all T1–T5 committed; `rg -n "WEB_PROFILE|retrieval_mode|DEMO DATA" specs/ docs/ AGENTS.md` shows consistent naming; grep sweep for "Web Router"/wrong spellings; sibling WIP files remain unstaged.
- **T6 — Backend provider + service (code; requires P1 skeleton — see §2).** `uv add "webrouter==0.16.0"` to backend; `providers/web.py` (profile resolution incl. unset⇒mock; lazy live init; Budget+timeout caps; exception translation; mock provider reading fixtures); `services/webresearch/` per §4.1 (topic templates, relevance screen, URL policy, dedupe, outcome machine, report builder) — all deterministic given provider outputs.
- **T7 — Ingest adapter:** fetched markdown bytes → `documents` + `document_versions` via the main ingestion service (upload-equivalent creation: sha256, storage, attribution columns, `queued`); already_ingested/needs_confirmation paths; no UPDATE/DELETE anywhere.
- **T8 — API + dashboard:** route `routes/research.py`; `provider_status.web`; offline-deterministic behavior under `mock`/`off`.
- **T9 — Seed & fixtures:** extend seed mock-site with 2–3 manufacturer pages inside the seed-manifest allow-list; extend `tests/fixtures/make_fixtures.py` with third-party web fixtures + canonical canned-search fixture map (topic template → deterministic result list); URLs/authors/content explicitly DEMO-labeled; no hand-committed binaries.
- **T10 — Frontend (optional, cut-first):** research panel per T2 frontend spec; badges; failure list; uses only the internal endpoint.
- **T11 — Demo/rehearsal:** optional demo beat + `scripts/demo.sh` runs with `WEB_PROFILE=webrouter` and `WEB_PROFILE=mock`; drill: block network → research falls back with DEMO DATA labels visible; README runbook sections.
- **CP-B checkpoint (code):** §6 suites green + all commands of record green + zero network in pytest (verified by CI run without env keys).

## 6. Validation plan (all automated tests: mock fixtures only; **never the network**)

New non-AT suites (extend `specs/testing-and-acceptance.md` §5 accordingly):
1. `test_research_mock_end_to_end` — `WEB_PROFILE=mock`: research run → documents created (attribution columns set, retrieval_mode=mock, is_demo_data=true) → (with MockLLM path) claims trace to `url`-locator evidence with verbatim passages; report lists every page.
2. `test_research_live_then_fallback` — monkeypatch the live adapter to raise (network error) / return empty-failure (`ExtractFailedError`, per-URL `failures`, `DeadlineExceededError`): fallback engages; every fallback page labeled `retrieval_mode=mock, is_demo_data=true`; report `fallback_engaged=true`; live-kept pages stay `retrieval_mode=live`; **no unlabeled mixing**.
3. `test_research_honest_zero` — simulated live success returning irrelevant/empty-ish results: zero relevant pages reported; **fallback does not engage** (absence of relevance ≠ retrieval failure).
4. `test_research_failure_records` — per-URL failures surface with WebRouter's reason kinds; successful pages still ingest.
5. `test_research_dedupe_and_versioning` — same page re-fetched: same sha ⇒ `already_ingested`; changed bytes ⇒ `needs_confirmation` (+ `change_events` only after human confirm) — web sources obey the same versioning rules as uploads.
6. `test_publisher_class_and_domains` — manufacturer-domain URLs classified first/high; third-party labeled distinctly; ordering deterministic.
7. `test_web_profile_hygiene` — `WEB_PROFILE=off` ⇒ endpoint returns `provider_off` payload and **no `WebRouter` client is constructed** (monkeypatch constructor to raise); ` WEB_PROFILE` unset ⇒ mock provider active, no client constructed; publish/claims flows unaffected either way.
8. Determinism: same fixtures ⇒ identical reports byte-for-byte across two runs (mock profile).
Commands of record unchanged: `cd backend && uv run pytest && uv run ruff check .`; `cd frontend && npm run lint && npm run build`; AT-001–016 untouched. Privacy suites must stay green (web pages are public sources; public passport isolation unchanged).

**Compliance matrix (owner's architecture requirements → enforcement → test):**

| Requirement | Enforcement | Test |
| --- | --- | --- |
| Same interface + normalized schema for live & mock | provider JSI + own pydantic models; no `web_router` types outside adapter | #1, #2 |
| No silent mixing | retrieval_mode/is_demo_data on every row + API response | #2 |
| Retrieval mode + provenance in responses | report schema fields url/title/provider/cost/retrieved_at | #1, #2, #8 |
| Mock ≠ real evidence | DEMO DATA labels end-to-end; fallback only for known fixtures | #2, #3 |
| Modular/replaceable | pinned version + adapter-only imports | #7 + review |
| Tests never hit network | mock/unset-mock only in pytest; live paths via monkeypatch | #2, #3, #7 |

## 7. Risks & cut order

1. **Deadline (Nov 29 12:00):** T1–T5 are small and unblock correctness-shaped code; the research endpoint+UI is **cut-first after `/api/ask`** (vertical slice/passport never depend on it); remaining cut order unchanged (Chroma→BM25 → agent 6→2 → UI polish). Never cut: approval gate, allow-list projection, provenance, versioning, QR.
2. **Developer-preview API churn (webrouter <1.0):** exact pin 0.16.0 + adapter isolation; upgrade = reviewed change (D-013).
3. **No P1 skeleton yet (main workstream racing):** docs land independently; code tasks gate on skeleton presence (§2); if missing, coordinate — do not fork a private skeleton.
4. **Live search returns irrelevant noise for a fictional manufacturer:** honest-zero rule (D-014); demo relies on mock-site manufacturer pages + labeled fixtures; a live run at demo time shows real third-party general results (or honest zeros) — never fabricated ones.
5. **Keyless provider flakiness at demo:** Budget/timeouts + fallback drill rehearsed; `WEB_PROFILE=mock` full-demo path rehearsed as the guaranteed-deterministic fallback.
6. **Browser-extra temptation (JS pages):** refused — out of scope; such pages surface as live failures, labeled, never forged.
7. **Evidence integrity:** extracted markdown stored verbatim; evidence = verbatim passages with `url` locator; DEMO DATA labels visible everywhere; no claim value is ever auto-verified (human gate unchanged — AT-016 spirit extended to research).

## 8. Out of scope / preserved (V0)

- No `answer`/`research`/`live_data`/browser/MCP usage; no crawling, pagination, or scheduled re-fetch/change-detection for web sources (V1 notes only); no new database tables; no changes to claim statuses, publish gate, allow-list projection, AT numbering, AT fixtures, RAG pipeline, or the existing httpx mock-site ingestion path; no AWS; no auth. `specs/v1/` untouched except the optional read-only note. The public passport and privacy rules are unaffected: research touches only the internal operator space and public *web* sources.
