# AIForgeIQ V0 — Documentation, Specification & Build Plan

**Deadline:** Sun **Nov 29, 2026, 12:00 PM** (owner-imposed hard cutoff; all checkpoint ordering below is driven by it).
**Goal:** One reliable local-first vertical slice: upload → extract → evidence-link → validate → human review → publish DPP → QR — plus the Autonomous Change Impact Agent as the differentiator.
**Hard rule from owner:** No code before Phase 0 docs. Deterministic code owns approvals/status/publication. No autonomous publishing. No AWS work in V0.

---

## Part A — Documentation audit digest (input for `docs/documentation-audit.md`)

Repo state before this plan: empty git repo (no commits), `AIForgeIQ_Project_Brief_V0_V1.pdf`, `Avonbrook/` corpus (~110 files), no AGENTS.md, no README, no code. No existing docs to preserve — this audit is the first-ever documentation baseline.

**Audit method & limitation (must appear in the audit doc):** All `.eml`, `.csv`, `.txt`, `.docx`, `.xlsx` files were fully read (Read tool parses DOCX/XLSX natively). **PDFs and images could NOT be inspected** during planning (model cannot ingest PDFs; `python3`/`pdftotext`/`unzip`/`tar` blocked by session shell rules). The owner pasted the project-brief text verbatim, which is therefore treated as verified. All PDF facts below are inferred only from cross-references in readable files and MUST be confirmed by the implementation agent in Phase 1's *truth-verification task* (PyMuPDF extraction) before the demo script is frozen. Do not present unverified PDF content as fact.

### A.1 The business scenario (from EML evidence, fully verified)
- Buyer **Lindqvist & Haag GmbH (Bremen)** requested a structured DPP dataset for **AMB-230** (12 points, deadline 2026-10-15) — `Avonbrook/02_Sales/LindqvistHaag/DPP_data_request_AMB-230_LH.eml`.
- Follow-up: their **30% recycled-content value is "typical/average"; buyer demands lot-level values + supplier source doc** — `RE_DPP_data_lot_level_followup.eml`.
- Manufacturer's **existing draft DPP (21 rows, 4 open `[TBD]`)**: `Avonbrook/05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx` — product name, IDs, HS code (to confirm), materials (6061-T6 angle + 6061-T651 plate, ER4043 filler, 4× M6 A2 screws Taiwan), mass 1.24 kg (source: spec sheet), recycled 30% (typical), carbon 2.1 kg CO2e/kg (typical), origin "Québec, Canada", lot ref `[TBD]`, welding cert `[TBD]`, substances `[TBD]`, per-part carbon `[TBD]`.

### A.2 Planted conflicts / gaps the platform must surface (each provenance-backed)
1. **Mass conflict:** 1.24 kg (DPP draft ← spec sheet PDF) vs **1.42 kg** (`AMB_Series_Engineering_BOMs_2026.xlsx`, AMB-230 tab).
2. **Origin contradiction:** draft claims "Québec, Canada" (typical, fiche technique) but Alumarel's order confirmation email (`Alumarel_FR/Confirmation_commande_courriel.eml`, PO-26-0117, exact May-2026 order) states delivery uses an **"imported billet"**; origin tracker's *melt/cast* column is **empty** for both aluminium inputs, Alumarel CUSMA cert: **No**.
3. **Typical vs lot-level:** buyer explicitly rejects typical values — real-world "supplier-reported fact ≠ product-level claim" case (the brief's core evidence rule).
4. **ISO 9001 status:** NOT certified — "in progress" (ISO memo, capability statement DRAFT: "we cannot claim ISO 9001 certification"). Supplier Alumarel ISO 9001 **valid** (ASL QC-EX-5521). Jorvantek (Taiwan screws) **not evaluated / not on ASL**.
5. **Welder risk:** Ewa Zielinski (AMB-230 TIG per routing) ticket **LAPSED May-2026** but still assigned; welding-cert `[TBD]` in draft. WPS WPDS-07 is for steel MIG.
6. **Weak evidence:** HS code 7616.99 rests on Wen's informal notes; draft cites "costing sheet" (which lacks HS codes). CMM never calibrated → FAI evidence questionable.
7. **Two fiche-technique editions exist** (`Fiche_technique_6061-T6_rev2025.pdf`, `rev2026-05.pdf`, French; Alumarel publishes only in French → multilingual extraction + translation provenance). Paul used the 2025 edition. **Actual v2 values unverified until Phase 1's truth-verification task.**
8. **Mill/factory certs for the real lots:** `Alumarel_FR/Certificat_usine_CU-25-0187.pdf`, `CU-26-0611.pdf` — likely lot-level recycled/origin evidence (unverified).
9. **Noise:** `99_Misc/` (fantasy hockey, lunch orders…), EDI files, tariff emails — classification must mark irrelevant.
10. **Privacy traps (never ingest / never public):** `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `capability-statement-2026-DRAFT.docx` ("INTERNAL DRAFT — DO NOT DISTRIBUTE"), internal ISO memos with PII. Rule: excluded from demo corpus; asserted by test.

### A.3 DPP blocks → demo evidence map (V0, PDF/XLSX/webpage formats only)
- **Identity:** `AMB-230_Product_Spec_Sheet.pdf`, `AMB_Series_Product_Overview.pdf`, mock webpage, BOM xlsx. Manufacturer: **Avonbrook Precision Works (Example) Inc., 77 Millrace Industrial Rd, Stratford ON**.
- **Materials:** `AMB_Series_Engineering_BOMs_2026.xlsx` (AMB-230 tab), fiche PDFs (rev2025 + rev2026-05), Paul's DPP draft xlsx.
- **Origin/Manufacturing:** `Origin_Tracker_DRAFT_Kelsey.xlsx`, `AMB-230-D01_RevA.pdf`, `Routings_AMB-2xx.xlsx`.
- **Sustainability:** `Certificat_ISO9001_Alumarel.pdf`, `Quality_Policy_signed_2025.pdf`, fiche PDFs, CU mill certs.

---

## Part B — Resolved decisions (owner-confirmed; record verbatim in specs)

1. **Demo grounding:** live demo = **real Avonbrook corpus subset**; products/manufacturer as evidenced. Automated acceptance tests = **clearly-labeled synthetic fixtures** preserving the brief's exact 35%→20% v1→v2 story (AT-002/007/008). No real product data fabricated.
2. **Naming:** evidence-backed **"Avonbrook Precision Works (Example) Inc."** everywhere (tenant + DPP Manufacturer field). "AMB Manufacturing" (older prompt phrasing) is retired.
3. **RAG-Jev (exact owner definition; naming rule: the subsystem is always written "RAG-Jev", never "JEV RAG"/"jev-rag", in all AIForgeIQ-authored docs and specs — the brief's older phrasing is superseded):** *"RAG-Jev is a Retrieval-Augmented Generation (RAG) architecture that uses Jev — a non-generative 'System One' classification model from TypeSafe AI — to filter, rerank, and gate retrieved context before an LLM generates an answer. Jev evaluates inputs against defined questions in parallel and returns calibrated probabilities across typed judgment formats — Choice, Score, and Noul — to cut latency and cost vs. full LLMs for intermediate pipeline decisions."*
   - Candidate pool: **rank-bm25 + sentence-transformers all-MiniLM-L6-v2 (local CPU) in Chroma** (persistent, metadata filtering), RRF fusion.
   - Jev behind a **provider-like JSI with env-configured endpoint/key**; **verify actual API/auth/response schema against official TypeSafe AI docs before implementing — do NOT fabricate endpoint/response format**. Never assume Jev is on OpenRouter.
   - **Fallback:** deterministic rule-based evidence grading implementing the **same interface**; demo must never fail solely because Jev is down.
   - **OpenRouter** is the separate generative provider (structured DPP claim extraction, agent reasoning).
   - **Degraded mode:** with Jev AND OpenRouter unavailable, the app still supports ingestion, local retrieval, evidence inspection, and manual claim creation/verification.
   - **Amendment (2026-11-28, D-010 — see `.kilo/plans/1795839299956-standard-rag-default-refactor-plan.md`):** the **candidate pool above is the "Standard RAG" default pipeline** (BM25+vector+RRF k=60+StandardReranker+ContextSelector); **Jev is demoted to an optional enhancement** (rerank scores + judge) behind the `Reranker`/`JevProvider` JSIs, never initialized when disabled and never required by the default path. "RAG-Jev" now names only the Jev-enhanced configuration. The original owner-confirmed definition text in this item is retained as the historical record describing that enhancement mode.
4. **OpenRouter:** owner has key+credits; model id env-configured (`OPENROUTER_MODEL`), default chosen at build time from the current catalog (JSON-capable mid-tier); deterministic **MockLLM profile** for tests/rehearsal.
5. **Timeline:** hard cutoff Nov 29 12:00; follow the brief's ordered build sequence (skeleton → parsing/versioning → extraction/evidence → review/passport → change agent → frontend integration → tests/rehearsal), checkpoint-gated, vertical slice front-loaded.
6. **Spec corpus:** lean terse set (~14 docs, Part C Phase 0) as implementation source of truth; full PDF tree deferred.

---

## Part C — Phase plan (ordered, checkpoint-gated)

**Execution note (for the implementation agent(s)):** Phases run in order, but Phases 2–3 (backend) and the Phase 6 frontend shell may proceed in parallel by separate agents once Phase 0 specs + Phase 1 skeleton land; Phase 5 depends on Phases 3–4; Phase 7 is last. Report actual commands and results at each checkpoint; append consequential choices to `docs/decisions-log.md`; commit at phase checkpoints.

### Phase 0 — Documentation & engineering rules (blocking; runs before any code)
Produce, terse (1–3 pp each), nothing source-code:
1. `AGENTS.md` (root; none exists) — Kilo/agent engineering rules: brief §14 verbatim policies (specifications are source of truth; V0 local-first; deterministic ownership of approvals/status/versioning/publication; provenance preservation; tests with each feature; report real commands/results), repo layout, env setup, lint/format/test commands, decisions log pointer, "verify Jev docs before wiring" rule.
2. `README.md` — quickstart (`uv sync`, `npm i`, env vars, `scripts/dev.sh`), demo runbook pointer.
3. `docs/documentation-audit.md` — from Part A above: files inspected (list with paths; ~30 EML/CSV/TXT + 15 DOCX + 12 XLSX fully read), PDF/image limitation statement, findings, conflicts table, requirements extraction (L&H 12-point → block mapping), privacy traps, reuse plan; references with file paths (page numbers where PDFs later verified).
4. `docs/source/AIForgeIQ_Project_Brief_V0_V1.pdf` — **copy** (never mutate originals) of the brief.
5. `specs/overview.md` — vision, V0 scope/exclusions (brief §4), demo beat sheet (brief §2 end-to-end story with real-doc substitution).
6. `specs/requirements.md` — DPP field set (below), 4 blocks, statuses, AT-001–016 mapped to fixtures, out-of-scope list.
7. `specs/architecture.md` — components, LangGraph graphs, provider JSIs (OpenRouter, Jev, fallbacks), degraded-mode ladder, repo layout, port map (FastAPI :8000, Next :3000), data flow.
8. `specs/database-schema.md` — SQLite/SQLAlchemy: `manufacturers, users, products, documents, document_versions, claims, evidence, claim_evidence, change_events, passport_versions` (brief §9; V0 may keep `users` minimal).
9. `specs/document-ingestion.md` — formats (PDF/PyMuPDF, XLSX/openpyxl, webpage/httpx fetcher), immutable versioning + sha256, version-dedup policy (normalized title + doc_type + counterparty, human confirm), chunk/provenance unit spec (page/sheet/row/cell + offsets + hash), noise & PII exclusion rules, French-language handling.
10. `specs/rag-pipeline.md` — RAG-Jev stack (Part B.3), chunk indexing, RRF, Jev judgments (Choice/Score/Noul) for filter/rerank/support-grade, rule-fallback algorithms; states the naming rule (subsystem = RAG-Jev; model = Jev).
11. `specs/autonomous-change-impact-agent.md` — LangGraph loop ≤6 iterations (V0), 6 read-only tools (search_documents, get_document_versions, search_claims, retrieve_evidence, compare_claims, generate_impact_report), impact-report JSON schema, boundaries (cannot approve/publish; untrusted-doc prompt-injection note; cite evidence IDs; unresolved→needs-review not guesses).
12. `specs/claim-lifecycle.md` — statuses `extracted→needs_review→verified|rejected` (human approval only), auto-`needs_review` on change events (deterministic service, agent only recommends), history immutability, completeness formula, publish gate, public allow-list projection, supplier-typical vs product-level applicability tagging.
13. `specs/api-specification.md` — brief §10's 10 endpoints + QR PNG endpoint; request/response schemas; public vs internal split.
14. `specs/frontend-specification.md` — 4 experiences (Knowledge Workspace, Evidence Intelligence, Change Impact Center, Buyer Passport incl. Source & Gap X-Ray toggle), completeness widget, provenance-first UX, guardrails.
15. `specs/v1/production-architecture.md` — V1 only: Lambda + S3 + Postgres candidate, async jobs, brief §5–6 constraints, open-decision list (API Gateway, hosting pattern, auth, secret mgmt…). **No implementation in this window.**
16. `docs/decisions-log.md` — ADR-lite entries (decision / rationale / date / supersession) seeded from Part B of this plan: demo grounding, Avonbrook naming, RAG-Jev definition + naming rule, provider/fallback policy, publish gate, phase order. Every later consequential choice appends here.

**Checkpoint D0:** all docs written, committed; implementation gate opens.

### Phase 1 — Skeleton & data spine
- Monorepo: `backend/` (FastAPI, uv, ruff, pytest), `frontend/` (Next.js + TS + Tailwind), `seed/` (corpus manifest, mock webpage, AT fixtures), `data/` (gitignored: SQLite + uploads + Chroma), `scripts/`.
- `.env.example`: `OPENROUTER_API_KEY, OPENROUTER_MODEL, JEV_API_URL, JEV_API_KEY, PUBLIC_BASE_URL=http://localhost:3000, DATABASE_PATH, UPLOAD_DIR, LLM_PROFILE=mock|openrouter|off, JEV_PROFILE=rule|jev` — plus **`RAG_CONTEXT_TOKEN_BUDGET` (optional, default 6000)**. The `JEV_*` vars are **optional** (Jev enhancement only; unset = Standard RAG only; **no `TYPESAFE_API_KEY` ever**). (Amended per D-010: env vars configure the *optional Jev enhancement provider*; the default retrieval architecture is **Standard RAG**.)
- SQLAlchemy models per `specs/database-schema.md` + `create_all` + seed script (`python -m backend.seed`) creating 1 manufacturer (Avonbrook), 1 product (AMB-230), fixture documents.
- `POST /api/documents/upload` → immutable `document_versions` (sha256, stored bytes outside DB), `GET /api/documents`. Next.js runs, FastAPI runs, CORS wired. **Checkpoint: app runs locally.**
- **Phase 1 truth-verification task (do early, results → audit-doc addendum):** PyMuPDF text-extract: `AMB-230_Product_Spec_Sheet.pdf`, both fiche PDFs, `CU-25-0187.pdf`, `CU-26-0611.pdf`, `AMB-230-D01_RevA.pdf`, `Quality_Policy_signed_2025.pdf`, `Certificat_ISO9001_Alumarel.pdf`, `AMB_Series_Product_Overview.pdf` (plus, opportunistically, `KDubHacks2026_Manufacturing_AI_Participant_FAQ.pdf` for submission/demo logistics only). Record actual values (mass, recycled %, carbon, cast country, cert IDs) in `seed/demo_data_manifest.md`. **Select the real change-trigger pair:** (a) fiche rev2025 → rev2026-05 if values differ; else (b) fiche-typical vs CU-26-0611 lot values; else (c) synthetic `supplier_declaration_v2` fixture (labeled DEMO FIXTURE) for the live demo. Automated ATs use synthetic v1/v2 (35%→20%) per Part B.1 regardless.

### Phase 2 — Parsing & local retrieval
- Extractors: PDF (page-level text blocks), XLSX (sheet/row/cell provenance), webpage (httpx against mock page `seed/mock-site/amb-230.html` served statically), plaintext fallback (EML etc. optional).
- Chunk → evidence-unit records (provenance + hash); Chroma collection + BM25 index over corpus; RRF search API + **standard reranker + ContextSelector (token budget)** — zero-Jev operation (works with the entire `JEV_*` family unset). **Checkpoint: documents stored, versioned, full-text searchable.**

### Phase 3 — Extraction & evidence intelligence
- LangGraph `ingestion_graph`: parse → classify (doc_type; irrelevant/noise → park with reason; PII-deny list enforced before indexing) → extract candidate claims per doc_type prompt (Pydantic structured output; French input → English value + original-text provenance) → Standard RAG retrieve (BM25/vector → RRF → standard rerank) → link evidence with support assessment via `JevProvider.judge` (RuleGrader default, optional Jev) → validation pass (conflicts across claims — e.g., 1.24 vs 1.42 kg; gaps — `[TBD]`, missing lot evidence; applicability tags: supplier-typical vs product-level).
- Processing model (architect decision): `POST /api/products/{id}/process` **does not run the graph in-request**; it queues an in-process background worker thread and returns immediately. Status lives on `document_versions.ingest_status` (`queued|parsing|extracting|linking|complete|failed` + error string); UI/API polls `GET /api/documents` and `GET /api/products/{id}/claims` for progress. Single-user local demo — no external queue. **Checkpoint: AMB-230 corpus extract yields claims tracing to real passages, conflicts/gaps flagged.**

### Phase 4 — Review, passport, QR
- Review Center: approve/reject/edit per claim (`POST /api/claims/{id}/approve|reject`), **manual claim-entry form** (the degraded-mode path when auto-extraction is off — creates a claim with status `needs_review`, optional user-supplied evidence link), **conflict-resolution flow** (when a field has competing extracted values, the operator approves one and rejects the rest with a reason note; both decisions stay in history), completeness recompute (fields verified / total defined per `specs/requirements.md`), publish action → immutable `passport_versions` snapshot with unguessable `public_id`.
- Gate (architect decision recorded in specs): publish enabled when **every block has ≥1 verified claim**; completeness % displayed in dashboard + passport. Re-publishing after a change creates a new `passport_versions` row; the **QR's `public_id` is stable across versions** and always serves the latest published snapshot (AT-013/014 both hold on republication).
- Buyer passport: allow-listed projection only (`GET /api/passport/{public_id}`); approved summary view + **Source & Gap X-Ray toggle** (evidence names/types/page refs — never raw private files or snippets of internal/PII docs); QR PNG (qrcode lib) encoding `${PUBLIC_BASE_URL}/passport/{public_id}` (README documents LAN-IP for phone scanning). **Checkpoint: human approval updates passport; AT-013/015/016 hold.**

### Phase 5 — Autonomous Change Impact Agent
- Version-detection on upload (same logical doc → new version; confirm in UI). LangGraph agent per `specs/autonomous-change-impact-agent.md`: compare versions, find dependent claims, Standard RAG-retrieve old/new evidence, investigate applicability (supplier % ≠ product %; lot vs typical; effective period), emit structured impact report (evidence IDs, uncertainty, recommended actions), deterministic service then flips affected claims `verified→needs_review` and drops them from public projection until re-approval. **Checkpoint: revised declaration (per Phase-1 verified pair) finds the dependent recycled-content claim end-to-end.**

### Phase 6 — Frontend integration
- Four experiences wired end-to-end; processing-activity view; investigation trace UI; conflict/gap surfacing; completeness widget. Keyboard-degradable, minimal-but-clean Tailwind. **Checkpoint: full workflow usable from browser.**
- **Late optional item (cut-first; R16/D-012):** `POST /api/ask` grounded answers + Knowledge-Workspace **Ask box** (answer + evidence citation chips; search-parity view when `LLM_PROFILE=off`). Lands after the P4 vertical slice; internal operator endpoint only; never a dependency of the passport flow.

### Phase 7 — Tests, acceptance, rehearsal

- pytest: parsers, versioning immutability, RRF, rule-grader, completeness, lifecycle guards, publish projection isolation; API integration test (upload→process→claims→approve→passport); **AT-001–016 as automated fixture-based tests (synthetic 35%→20%)** + demo-script checklist for corpus-dependent items; `scripts/demo.sh` one-command scenario; `ruff check` + frontend `npm run build` green; README runbook; commit milestones.
- AT fixtures are **generated deterministically by a script** (`tests/fixtures/make_fixtures.py`): PDFs via fpdf2 (supplier declaration v1 35% / v2 20%, product spec, manufacturing record), XLSX via openpyxl, webpage fixture as static HTML — so the parsers under test handle real file formats, no hand-committed binaries. **Checkpoint: end-to-end demo works twice in a row.**

---

## Part D — Design baseline (authoritative for specs; keep terse)

**Core vocabulary (pin these exact meanings in AGENTS.md + specs; challenge vagueness on sight):**
- **Operator** — the implicit single manufacturer user of the dashboard in V0 (no auth, no accounts; "users" table exists only as data-model stub).
- **Public visitor** — anyone with the passport `public_id` URL; sees only the allow-listed projection; has no UI path to internal data.
- **Field** — a named slot in the DPP field set (Part D below), e.g. `net_mass_kg`; the completeness denominator.
- **Claim** — a candidate value for a field, extracted from (or manually entered against) a specific `document_version`, with 0+ evidence links and a lifecycle status. Multiple claims may compete for one field.
- **Evidence unit** — an immutable extracted passage (page/sheet/row/cell + offsets + hash) from a specific document version; provenance is mandatory and never paraphrased away.
- **Applicability tag** (`evidence_scope`) — every claim carries one of `product_level | supplier_lot | supplier_typical | unknown`; the brief's evidence rule ("supplier % ≠ product %") is enforced as validation logic against this tag, not vibes.
- **Change event** — a detected new version of an already-ingested logical document, with investigation status and a persisted impact report.
- **Impact report** — the agent's structured, evidence-ID-cited output (changed values, affected claim IDs, applicability questions, uncertainty, recommended actions); it recommends only — a deterministic service flips affected claims to `needs_review`.
- **Passport version** — an immutable published snapshot; publishing is a human action; `public_id` is stable across versions.

**Edge-case policies (encode in specs + tests):**
1. **Multi-product workbooks:** `AMB_Series_Engineering_BOMs_2026.xlsx` holds five product tabs — ingestion indexes per-sheet with sheet provenance; extraction is product-scoped (target product AMB-230); AMB-210/220/240/250 content is classified+indexed but never yields claims for the AMB-230 product record.
2. **`[TBD]` placeholders** ([TBD], blank, "to confirm") extract as **gap signals** on the field, never as claim values.
3. **Same-file re-upload:** identical sha256 → no new version; UI reports "already ingested".
4. **Unparseable/empty-text documents** (scans, images): stored + listed as sources with `ingest_status=unparseable`; excluded from index; no claims. (V0 has no OCR.)
5. **Competing values for one field:** both claims persist; validation marks a `conflict`; only human approve/reject resolves (approve-one, reject-others with reason).
6. **French sources:** claim values may be normalized to English, but the evidence unit retains the original French text verbatim + note; UI shows both.
7. **Privacy guardrail:** PII/internal-only docs (HR export, internal drafts) are blocked from the demo corpus by manifest allow-list; a test asserts public API responses never contain corpus-internal markers ("DO NOT SHARE", "INTERNAL").
8. **Agent budget exhaustion:** if after 6 iterations questions remain, the report ends with explicit `unresolved_questions` → needs-review, never a guess.
9. **Old-version claims:** a new version never mutates or deletes prior claims/evidence; the deterministic flip to `needs_review` is recorded as history.
10. **Degraded-mode parity:** every UI action reachable without providers must also be exercised by at least one test with `LLM_PROFILE=off` and `JEV_PROFILE=rule` **or the `JEV_*` environment unset** (manual entry → approve → publish path).
11. **Operator edit semantics:** editing a claim stores the new value flagged `edited_by_operator=true` while the original extracted value, evidence links, and prior decisions remain in history; an edited claim is set (back) to `needs_review` and requires an explicit approve to become `verified` — LLM output can never masquerade as an operator edit.

**DPP field set (V0):**
- Identity: product_name; product_identifier (AMB-230 / LH-SB-0230); manufacturer (name+address); product_description; drawing_revision.
- Materials: main_materials; alloy; composition (typical % by mass); filler_metal; other_materials; net_mass_kg.
- Origin: country_of_manufacture; manufacturing_site; material_supplier; supplier_site; country_of_metal_cast (⊥ gap); hs_code (⊥ weak evidence); manufacturing_process (routing).
- Sustainability: recycled_content (⊥ typical vs lot); carbon_footprint_per_kg; carbon_footprint_per_part (⊥ TBD); substances_of_concern (⊥ TBD); end_of_life_recyclability (⊥ nothing on file); repairability_disassembly; quality_certifications (ISO "in progress", supplier Alumarel valid).

**Statuses/ownership:** deterministic code owns approvals, status transitions, versioning, completeness, publication; LLM/agent never do. Public passport = explicit allow-list projection of `verified` claims only; needs_review auto-drop is deterministic. Every claim carries evidence IDs + source version + review timestamp.

**Provider JSIs (one interface, env-switched):** `LLMProvider.generate_structured(prompt, schema)` → OpenRouter|MockLLM; `JevProvider.judge(...)` → Jev(Typesafe AI; verify docs first)|RuleGrader (same output shape, calibrated-probability-compatible semantics); **`Reranker.rerank(query, units)` → StandardReranker (deterministic default — D-011; future cross-encoder drop-in) | JevReranker (`JEV_PROFILE=jev`, lazy init, never initialized when disabled)**. **ContextSelector** (vocabulary): deterministic whole-unit token-budget context assembly — `RAG_CONTEXT_TOKEN_BUDGET` (default 6000), estimator `ceil(chars/4)+30`, reranked order, whole units only, top-1 clamp, unit cap ≈40.

**Degraded ladder (amended per D-010):** (1) `LLM=openrouter` + optional `JEV=jev` (enhanced mode, docs-verified first); (2) `JEV=rule` — default — Standard RAG fully active (RuleGrader judge + StandardReranker); (3) `LLM=off` → skip auto-extraction (manual claim entry); (4) everything off and the **entire `JEV_*` family unset** → ingestion + Standard RAG search + `/api/ask` search-parity + evidence inspection + manual verify/publish still work. Demo must survive profile combos; rehearse with `LLM_PROFILE=openrouter` (+ `JEV_PROFILE=jev` iff docs verified) and with all providers off and `JEV_*` unset.

**V0 exclusions (brief §4 + owner):** no auth (URL-space separation only), no multi-tenant, no ERP/EDI ingest, no AWS, no CUSMA/regulatory determinations, no file-format list beyond PDF/XLSX/webpage(+optional plaintext), image OCR out of scope.

## Part E — Validation plan
- Commands of record: `cd backend && uv run pytest`, `uv run ruff check .`, `cd frontend && npm run lint && npm run build`; demo `scripts/demo.sh`.
- AT mapping: AT-001..013, 015, 016 → automated fixture tests (synthetic supplier decl v1 35% / v2 20%, product spec fixture, manufacturing record fixture); AT-014 → QR link test + manual scan in rehearsal; AT-017..019 (V1) documented in `specs/v1/` only — out of window.
- Privacy assertions: HR export + internal drafts never in demo corpus; public API responses scanned for PII/internal-note markers in tests.

## Part F — Risks & cut-order
1. Jev API unverifiable/absent at build time → **never wired; Standard RAG fully covers V0** (RuleGrader stays in the same interface position as the deterministic judge; `StandardReranker` is the default rerank).
2. Real fiche editions may not differ → Phase-1 fallback chain (b)/(c) keeps the demo story intact.
3. OpenRouter flakiness mid-demo → mock-profile rehearsal script + cached demo DB snapshot before showtime.
4. Time crunch (hard Nov 29 12:00): cut in reverse priority — **(0) `/api/ask` + Ask box feature, then** (1) Chroma semantic → BM25-only; (2) agent iterations 6→2; (3) UI polish; **never cut**: approval gate, allow-list projection, provenance, versioning, QR.
5. Untrusted-document prompt injection (brief §7): parse-after-classify, doc content never enters system prompts as instructions; validated tool outputs only.

**Out of scope (V1, docs only):** AWS Lambda/S3, Postgres, auth/roles, multi-tenant isolation, background jobs, persistent tenant RAG — all captured in `specs/v1/production-architecture.md` per brief §5–6 constraints (no AWS services beyond Lambda+S3 without documented need + owner approval).
