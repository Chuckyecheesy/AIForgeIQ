# Decisions Log (ADR-lite)

Format: decision / rationale / date / supersedes. Append consequential choices here as they are made (AGENTS.md working protocol).

---

## D-001 — Demo grounding: real corpus for live demo, synthetic fixtures for acceptance tests

**Decision:** The live demo uses the real Avonbrook corpus subset (manufacturer/product as evidenced). Automated acceptance tests use clearly-labeled synthetic fixtures preserving the brief's exact 35%→20% v1→v2 supplier-declaration story (AT-002/007/008). No real product data is fabricated.
**Rationale:** Brief §2 demo entities are illustrative ("AMB Manufacturing", fictional values); the owner-selected corpus provides a richer, realistic story while fixture-based ATs stay deterministic and reproducible.
**Date:** 2026-11-27 (planning). **Supersedes:** brief §2 illustrative values (kept for AT fixtures only).

## D-002 — Manufacturer naming: "Avonbrook Precision Works (Example) Inc."

**Decision:** The tenant/manufacturer name is "Avonbrook Precision Works (Example) Inc." everywhere (tenant seed + DPP manufacturer field).
**Rationale:** Evidence-backed on every verified document (spec sheet p.1, overview p.1, CU certs client field). The brief's older "AMB Manufacturing" phrasing is retired to avoid conflicting names on screen.
**Date:** 2026-11-27 (planning). **Supersedes:** "AMB Manufacturing" (brief §2 illustrative table).

## D-003 — RAG-Jev definition and naming rule (owner-confirmed, verbatim)

**Status: superseded by D-042 (2026-11-29) — retained as history only.** Jev/TypeSafe AI was removed from the product, so nothing below describes the running system or a naming rule that still applies.

**Decision:** RAG-Jev is a Retrieval-Augmented Generation (RAG) architecture that uses **Jev** — a non-generative "System One" classification model from TypeSafe AI — to filter, rerank, and gate retrieved context before an LLM generates an answer. Jev evaluates inputs against defined questions in parallel and returns calibrated probabilities across typed judgment formats — **Choice, Score, and Noul** — to cut latency and cost vs. full LLMs for intermediate pipeline decisions.
The retrieval subsystem is always written **RAG-Jev**; the classification model alone is **Jev**. Never "JEV RAG"/"Jev-RAG"/"jev-rag" in AIForgeIQ-authored docs and code identifiers where avoidable.
**Candidate pool (V0):** rank-bm25 + sentence-transformers all-MiniLM-L6-v2 (local CPU) in a persistent Chroma collection (metadata filtering), fused with RRF.
**Rationale / constraints:** Jev sits behind a provider-like JSI with env-configured endpoint/key. **The actual API/auth/response schema must be verified against official TypeSafe AI docs before implementing — do NOT fabricate the endpoint or response format.** Never assume Jev is on OpenRouter. OpenRouter is the separate generative provider (structured DPP claim extraction, agent reasoning).
**Date:** 2026-11-27 (planning, owner-confirmed). **Supersedes:** brief's "JEV RAG" phrasing (naming only; semantics unchanged).

## D-004 — Provider fallback & degraded mode ladder

**Decision:** 
- ~~`JevProvider` JSI: `JEV_PROFILE=jev` (remote, docs-verified) | `JEV_PROFILE=rule`~~ — **removed by D-042:** there is no `JevProvider` and no `JEV_PROFILE`; `get_judge()` always returns the deterministic `RuleGrader`.
- `LLMProvider` JSI: `LLM_PROFILE=openrouter` | `mock` (deterministic, for tests/rehearsal) | `off`.
- Degraded ladder: judging is always the deterministic `RuleGrader` (D-042); OpenRouter off → skip auto-extraction (manual claim entry path); with the LLM off, ingestion + local search + evidence inspection + manual verify/publish still work. The demo must survive every profile combo.
**Rationale:** The demo must never fail solely because a provider is down; deterministic fallbacks also make ATs reproducible and satisfy the brief's degraded-mode requirement.
**Date:** 2026-11-27 (planning, owner-confirmed).

## D-005 — Publish gate and passport versioning

**Decision:** Publishing is enabled when **every DPP block has ≥1 verified claim**; completeness % = verified fields / 25 defined fields. Publishing is a human action creating an immutable `passport_versions` snapshot with an unguessable `public_id`. Re-publishing creates a new row; **the QR's `public_id` is stable across versions** and always serves the latest published snapshot (AT-013/014 both hold on republication).
**Rationale:** Brief §4/§8 + AT-013/014/016; deterministic code owns completeness and publication.
**Date:** 2026-11-27 (planning).

## D-006 — Phase order & checkpoint gating

**Decision:** Follow the brief §12 ordered build sequence (skeleton → parsing/versioning → extraction/evidence → review/passport → change agent → frontend integration → tests/rehearsal), checkpoint-gated per `.kilo/plans/`. Vertical slice front-loaded; hard cutoff Sun 2026-11-29 12:00. Cut in reverse priority if time-crunched: (1) Chroma semantic → BM25-only; (2) agent iterations 6→2; (3) UI polish. **Never cut:** approval gate, allow-list projection, provenance, versioning, QR.
**Date:** 2026-11-27 (planning, owner-confirmed).

## D-007 — PDF truth-verification performed in Phase 0; plan inferences corrected

**Decision:** The brief + 9 evidence-critical corpus PDFs were PyMuPDF-extracted during Phase 0 (audit addendum in `docs/documentation-audit.md`). Recorded corrections:
1. **Spec sheet mass is 1.42 kg** (p.1). The draft DPP's 1.24 kg cites the spec sheet but no such value exists there — the mass conflict is "draft alone vs four documents at 1.42 kg" (spec sheet, drawing, overview, BOM).
2. **The real change-trigger pair is fiche rev2025 → rev2026-05**: typical values are unchanged, but revision 2026-05-20 adds an explicit per-lot applicability rule (typical values don't apply to imported-billet lots) and a lot-level table with **lot 26-0611 → 0% recycled / 8.6 kg CO2e/kg**, corroborated by mill cert **CU-26-0611** (billet cast in the UAE, 0% recycled, PO-26-0117). The live demo's revised-document upload is therefore a *real* revision of a *real* document whose impact is an applicability change, not just a value swap.
3. Automated ATs remain on the synthetic 35%→20% fixtures (D-001); the real pair serves the live demo.
4. `Certificat_ISO9001_Alumarel.pdf` and `Quality_Policy_signed_2025.pdf` are image scans (0 extractable chars) → the V0 "unparseable" path (stored, listed, not indexed, no claims) is exercised by real demo data.
**Rationale:** Plan Part A demanded verified PDF facts before the demo script freezes; extraction unblocked this without waiting for Phase 1 tooling.
**Date:** 2026-11-27 (Phase 0). **Supersedes:** audit Part A "PDF facts are inferred only" caveat for the 10 extracted files.

## D-008 — Ingestion processing model: in-process background worker

**Decision:** `POST /api/products/{id}/process` does not run the LangGraph ingestion graph in-request. It queues an in-process background worker (thread) and returns immediately. Status lives on `document_versions.ingest_status` (`queued|parsing|extracting|linking|complete|failed` + error string); UI/API poll `GET /api/documents` and `GET /api/products/{id}/claims` for progress. Single-user local demo — no external queue.
**Rationale:** Long-running parsing+extraction must not block HTTP; simplest reliable option for a local single-operator V0; V1 replaces it with durable background jobs (documented in `specs/v1/`).
**Date:** 2026-11-27 (planning). **Supersedes:** none (architect baseline).

## D-009 — Spec corpus: lean Phase-0 set

**Decision:** V0 source-of-truth spec corpus is the lean set produced in Phase 0 (`specs/overview.md` … `specs/frontend-specification.md`, `specs/v1/production-architecture.md`) ∪ AGENTS.md/README/audit/decisions-log. The brief §15 full PDF tree (evidence-management.md, security-and-privacy.md, testing-and-acceptance.md, roadmap.md, 9 V1 docs) is deferred — their content is folded into the lean set for V0.
**Rationale:** Owner decision B.6: lean implementation-grade set within the deadline; consolidated PDF generation deferred.
**Date:** 2026-11-27 (planning, owner-confirmed).

## D-010 — Standard RAG is the default retrieval architecture

**Status: the Standard RAG half stands; the Jev optional-enhancement half is superseded by D-042** (Jev/TypeSafe was removed, not left disabled). The paragraphs below record the historical decision.

**Decision** (user-directed refactor, user-confirmed 2026-11-28): **Standard RAG** (BM25+vector hybrid, RRF k=60, deterministic score-based StandardReranker, token-budget deterministic ContextSelector, optional `/api/ask` grounded answers) is the primary system. ~~Jev becomes an optional relevance-scoring/context-selection enhancement behind the `JevProvider`/`Reranker` JSIs, configured by `JEV_PROFILE`/`JEV_API_URL`/`JEV_API_KEY` and surfaced in `provider_status`.~~ **Superseded by D-042:** Jev/TypeSafe is **removed**, not optional — there is no `JevProvider`, no `JevReranker`, no `JEV_*` setting and no model-enhanced mode; `Reranker=StandardReranker` and `judge=RuleGrader` are the only stages, and the subsystem is named **“Standard RAG”** without a Jev variant.
**Supersedes in part:** D-003 (definition/naming rule retained for the *enhancement mode*; the "gate must not be cut" mandatory-gate framing is superseded) and amends D-004's ladder order (unset-`JEV_*` becomes the rehearsed default bottom rung). Both are now fully superseded by D-042.
**Rationale:** Robustness/degraded-mode parity (R7/R12/R15), zero mandatory external AI dependency for retrieval, hackathon deadline safety (Nov 29 12:00 cutoff). Implemented via the spec amendments in `.kilo/plans/1795839299956-standard-rag-default-refactor-plan.md` (T1–T5).
**Date:** 2026-11-28.

## D-011 — StandardReranker = deterministic score-based composite

**Decision:** The standard reranker is a deterministic score-based composite, not a cross-encoder and not an LLM. Score (pure function of inputs; no network): `0.5·cosine(query_emb, unit_emb) + 0.3·lexical_overlap(query, unit) + 0.2·exact/numeric-entity-alignment bonus`, with modest locator-type weighting; both text sides normalized (lowercase, strip diacritics — French corpus — preserve numbers/units); query embedding computed once per pipeline call (reused from the vector leg). RRF (k=60) remains fusion of existing rankings — **fusion is not reranking, and the reranker must independently score candidate relevance** (tested separately: `test_standard_reranker_deterministic`, `test_fusion_vs_rerank_separation`).
**Evaluated:** (a) cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`) — best relevance, rejected for V0 (second ~90 MB model download, per-pair CPU latency on every retrieval consumer, CI weight); kept as a future drop-in behind the same `Reranker` interface. (b) **score-based composite — chosen** (zero new deps, deterministic, fast). (c) LLM-as-reranker — rejected (remote dependency, cost, non-determinism). (d) "RRF again" — rejected per the fusion-vs-reranking rule above.
**Rationale:** Simplest effective reranker that keeps CI offline/deterministic inside the deadline; interface preserved so a cross-encoder can replace it post-deadline (V1 window) without rework.
**Date:** 2026-11-28.

## D-012 — Minimal grounded-answer endpoint `POST /api/ask`

**Decision:** In scope (user-confirmed) as a **minimal grounded-answer endpoint**: `POST /api/ask` (question → Standard RAG retrieval → rerank → token-budget ContextSelector → LLM answer with evidence-ID citations) plus a small Ask box in the Knowledge Workspace. **Internal operator endpoint only — never part of the public passport URL space.** With `LLM_PROFILE=off` it returns the search-parity payload (`answer:null, result:"provider_off"`, evidence = retrieval results). Server-side deterministic guard strips/reports any cited evidence ID outside the selected context set (no fabricated citations). Evidence enters prompts as data blocks (prompt-injection defense). **Landing order:** implemented late (after the P4 vertical slice); **cut-first** under time pressure (the vertical slice and passport flow never depend on it). Tests: `test_ask_grounded_citations` (MockLLM), `test_ask_provider_off`.
**Rationale:** User-confirmed scope addition balancing demo value against the deadline; grounded citations keep the provenance rule (#6) intact end-to-end. Requires R16.
**Date:** 2026-11-28.

## D-013 — Phase 3 ingestion: deterministic extraction, source-unit evidence linking, provider degradation

**Decision:** The P3 ingestion graph is deterministic code around a thin provider seam:
1. **Extraction profiles:** `LLM_PROFILE=mock` (default) uses a deterministic rule-based extractor (`backend/app/ingestion/extraction.py`) over `Label: value` lines (PDF page / plaintext / webpage units) and spreadsheet label/value cell pairs (column A label, column B value, sheet-scoped to the product's part number). `off` skips auto-extraction (manual entry path). `LLM_PROFILE=openrouter` is **not wired in P3**: it logs a warning and degrades to `off` rather than emitting stub "model" claims — OpenRouter structured extraction remains an open task.
2. **Evidence linking is source-unit only:** each claim links the immutable evidence unit it was extracted from, graded by `RuleGrader.assess_support` (supports / contradicts / insufficient). Retrieval-based cross-unit corroboration is deferred to the Change Impact agent's read-only tools (P5); it keeps at most one source document version per claim's provenance (AT-002/AT-003) and avoids pulling unrelated units into a claim's provenance.
3. **Gaps:** `[TBD]`/blank/"to confirm"-style placeholders become **gap signals** — a claim row with `value = null`, `extraction_meta.is_gap = true`, status `needs_review` — never a claim value.
4. **Validation:** competing scalar values for one field create an unresolved `claim_conflicts` row and move the competing claims to `needs_review` (append-only `claim_status_history`). Ingestion never produces a `verified` claim.
5. **Privacy gate:** title/filename markers block before parsing; internal-text markers block after parsing. Blocked bytes are discarded, the document is recorded `privacy_blocked`/`parked` so the operator sees it arrived, and nothing is indexed or claimed.
6. **Degradation:** support assessment is always the deterministic `RuleGrader`; there is no judge profile to configure and no remote judge to construct (D-042). Relevance classification is keyword-based over extracted text; empty-text documents stay `relevant` so the parser's `unparseable` path still owns scans.
**Rationale:** Zero-network determinism for CI (R7/R12/R15), provenance integrity (AT-002/003), no fabricated provider contracts, and privacy traps provably absent from the index.
**Date:** 2026-11-28. **Supersedes:** none (implements plan Phase 3 within D-004/D-010 constraints).

## D-013 — Phase 3 ingestion: deterministic extraction, source-unit evidence linking, provider degradation

**Decision:** The P3 ingestion graph is deterministic code around a thin provider seam:
1. **Extraction profiles:** `LLM_PROFILE=mock` (default) uses a deterministic rule-based extractor (`backend/app/ingestion/extraction.py`) over `Label: value` lines (PDF page / plaintext / webpage units) and spreadsheet label/value cell pairs (column A label, column B value, sheet-scoped to the product's part number). `off` skips auto-extraction (manual entry path). `LLM_PROFILE=openrouter` is **not wired in P3**: it logs a warning and degrades to `off` rather than emitting stub "model" claims — OpenRouter structured extraction remains an open task.
2. **Evidence linking is source-unit only:** each claim links the immutable evidence unit it was extracted from, graded by `RuleGrader.assess_support` (supports / contradicts / insufficient). Retrieval-based cross-unit corroboration is deferred to the Change Impact agent's read-only tools (P5); it keeps at most one source document version per claim's provenance (AT-002/AT-003) and avoids pulling unrelated units into a claim's provenance.
3. **Gaps:** `[TBD]`/blank/"to confirm"-style placeholders become **gap signals** — a claim row with `value = null`, `extraction_meta.is_gap = true`, status `needs_review` — never a claim value.
4. **Validation:** competing scalar values for one field create an unresolved `claim_conflicts` row and move the competing claims to `needs_review` (append-only `claim_status_history`). Ingestion never produces a `verified` claim.
5. **Privacy gate:** title/filename markers block before parsing; internal-text markers block after parsing. Blocked bytes are discarded, the document is recorded `privacy_blocked`/`parked` so the operator sees it arrived, and nothing is indexed or claimed.
6. **Degradation:** support assessment is always the deterministic `RuleGrader`; there is no judge profile to configure and no remote judge to construct (D-042). Relevance classification is keyword-based over extracted text; empty-text documents stay `relevant` so the parser's `unparseable` path still owns scans.

**Rationale:** Zero-network determinism for CI (R7/R12/R15), provenance integrity (AT-002/003), no fabricated provider contracts, and privacy traps provably absent from the index.
**Date:** 2026-11-28. **Supersedes:** none (implements plan Phase 3 within D-004/D-010 constraints).

## D-014 — Conflict rules: gaps and multi-valued fields never conflict; real-corpus extraction calibration

**Decision:**
1. `detect_conflicts` compares **single-valued, non-gap** claims only. Gap signals (`value = null` / `extraction_meta.is_gap`) and the multi-valued set (`main_materials`, `other_materials`, `alloy`, `composition`, `product_identifier`, `product_description`, `quality_certifications`, `substances_of_concern`, `repairability_disassembly`, `manufacturing_process`) never create `claim_conflicts`; their competing claims stay as separate rows for human review.
2. An open conflict **absorbs later competing claims**: a subsequent document adding another value extends the unresolved conflict's `claim_ids` and moves the new claim to `needs_review`, instead of leaving an `extracted` claim beside an open conflict.
3. Real-corpus extraction calibration: label-window scanner for flattened PDF tables and `Label: value` text; spreadsheet label cells must be *primarily* the label with the next cell as value (so a `Source` cell like "Drawing AMB-230-D01 Rev A" cannot donate the neighbouring `done` status); `nominal mass`, `bill of materials` and `part no.` are non-field table labels; numbers must sit in the leading value line (a table that merely follows a label is not a value); part numbers are never read as negative numbers; French decimal commas are normalized; claim values keep the author's casing/accents while evidence keeps the verbatim text; RuleGrader grades the **verbatim raw value**, so unit normalization (draft `0.3` → 30 %, fiche `2,1` → 2.1) cannot produce a false `contradicts`.

**Rationale:** False conflicts destroy trust in the Review Center and would block the demo. Running the real AMB-230 corpus (product spec sheet, drawing, engineering BOM, Paul's draft DPP, Alumarel fiche rev2025, product overview) now yields 37 claims that all trace to verbatim evidence, exactly one genuine conflict (net mass 1.24 vs 1.42 kg, three competing claims), both `[TBD]` gap signals, and verbatim French provenance (`Contenu recyclé / typique / 30 %`) with `supplier_typical` scope.

**Known limitation:** the multi-variant marketing overview still yields material-description claims drawn from other variants' sections. They are multi-valued (conflict-free) and traceable, but extraction is not yet section-scoped to AMB-230 for prose documents; XLSX sheets remain product-scoped by sheet name. **Resolved by D-015.**
**Date:** 2026-11-28. **Supersedes:** none (refines D-013).

## D-015 — Product-scoped prose extraction and the repeatable real-corpus gate

**Decision:**
1. **Variant-section scoping for prose:** line-leading `AMB-###` markers are section headings. A candidate belongs to the nearest preceding heading; candidates under another variant's heading are skipped; content *before* the product's own heading in a multi-variant document is treated as series-level copy (no claim); and a following heading ends the value window — unless the heading *is* the value (a `P/N` cell `AMB-230` is not a boundary). Part numbers mid-sentence (`Drawing revision: AMB-230-D01 Rev A`) never truncate a value. XLSX scoping by sheet name is unchanged.
2. **Repeatable gate:** `scripts/verify_real_corpus.py` runs the six real Avonbrook AMB-230 documents through upload → process → claims on a throwaway DB with `LLM_PROFILE=mock` and no remote provider configured, printing PASS/FAIL per gate item and exiting non-zero on failure. It asserts: all versions `complete`; every non-gap claim traces to its verbatim evidence (raw value, numeric match, or value tokens — covers French `2,1` and draft `0.3`→30 %); exactly one `net_mass_kg` conflict (1.24 vs 1.42) with all competing claims `needs_review`; no auto-verified claims; both `[TBD]` gaps; accented French provenance with `supplier_typical` scope; and AMB-230 product scoping of the overview.

**Rationale:** D-014's limitation was wrong-product content, not multi-value material content — the marketing overview describes AMB-210/220/240/250 and series-level blurbs that must never enter the AMB-230 Review Center. Scoping at extraction keeps the conflict set honest while preserving the AMB-230 material claim. Committing the gate to `scripts/` makes the P3 checkpoint reproducible by anyone rather than a one-off shell heredoc.

**Result (2026-11-28):** 31 claims, all traceable; exactly one conflict (`net_mass_kg` ids covering 1.24 + two 1.42 claims); both gaps; French fiche verbatim (`recyclé`, 30 %, `supplier_typical`); the overview contributes exactly one AMB-230 `main_materials` claim and no cross-variant references. `uv run pytest` 91 passed; `uv run ruff check .` clean; gate exit 0.
**Date:** 2026-11-28. **Supersedes:** D-014's "Known limitation" (resolved).

## D-016 — Phase 4 red baseline: review/passport contract, actor guard, QR verification

**Decision:** P4 lands test-first on `phase4/red-unit-tests` (branched from the D-015 commit). The red suite pins:
1. **Review API:** `POST /api/claims` (manual entry, status `needs_review`, origin `manual`, optional evidence-unit link), `POST /api/claims/{id}/approve|reject|edit` (reject requires a reason; edit keeps the previous value in an appended `claim_status_history` row and returns the claim to `needs_review` with `edited_by_operator=true`), `POST /api/claim-conflicts/{id}/resolve` (approve one claim, reject the rest with `operator_reason`, recorded on `claim_conflicts.resolution`), and `GET /api/products/{id}` completeness (verified fields / 25 plus per-block verified/total).
2. **Actor guard (AT-016 at P4):** the human-only endpoints accept an optional `actor` label and reject agent/LLM actors with 403, so no agent integration can approve or publish through the review API. The full read-only agent tool boundary lands with the Change Impact Agent (P5).
3. **Passport:** publish returns 400 with a block-specific `detail` until every block has a verified claim; success returns `201 {version_no, public_id, payload}` with the allow-listed projection (identity/materials/origin/sustainability, `completeness_pct`, disclosures). Republication keeps `public_id` and the public endpoint serves the latest snapshot.
4. **Public isolation (AT-015):** `GET /api/passport/{public_id}` exposes only allow-listed keys — never evidence text, rejected values, internal markers or agent reports.
5. **QR (AT-014):** `GET /api/passport/{public_id}/qr.png` returns a PNG rendering exactly `${PUBLIC_BASE_URL}/passport/{public_id}` with the default `qrcode` rendering (`box_size=10`, `border=4`). No offline QR decoder is available, so the test compares pixels against a freshly generated QR; the rehearsal still includes a manual phone scan.
6. `qrcode[pil]` is the only new dependency.

**Rationale:** P4 is the trust boundary — deterministic human-only approval plus an immutable allow-listed public projection. Encoding the contract as failing tests first keeps the implementation honest and makes the P4 checkpoint mechanically checkable instead of a demo walkthrough.

**Status:** red baseline committed, then implemented as D-017 on this branch.
**Date:** 2026-11-28. **Supersedes:** none.

## D-017 — Phase 4 implementation: deterministic review service, allow-listed passport, QR

**Decision:**
1. **One deterministic service** (`backend/app/review.py`) owns the review and publication state machine; routes are thin (`api/routes/review.py`, `api/routes/passport.py`). The 25-field block map (identity 5, materials 6, origin 7, sustainability 7) is defined once and drives completeness, the publish gate and the projection.
2. **Lifecycle:** manual entry inserts `needs_review` with an explicit `from_status=None` history row (a first transition has no previous state); approve appends `verified` with the operator marker; reject requires a non-blank reason (400) and stores it in history; edit appends `needs_review` with `previous_value` in the history reason, sets `edited_by_operator=true`, preserves `extraction_meta.original_value`, and requires an explicit re-approve; conflict resolution approves one claim, rejects the rest with the reason, and stamps `claim_conflicts.resolution`.
3. **Actor guard:** any actor label containing "agent", or in `{agent, llm, model, ai, bot}`, is rejected with 403 before any read-modify-write — including on publish, so an agent integration cannot create a passport. Default actor is `operator`.
4. **Publish:** the gate checks blocks in fixed order and returns `400 publish gate: block <Name> has no verified claim`; success inserts an immutable `passport_versions` row whose payload holds only verified values, block/field completeness, source-free disclosures and `qr_target`. `public_id` is created once per product and reused across versions; the public endpoint reads only the latest row for that `public_id` and never queries claims/evidence.
5. **QR:** generated with `qrcode` defaults (`box_size=10`, `border=4`) for `${PUBLIC_BASE_URL}/passport/{public_id}`, so the PNG is a pure function of the stable public URL.
6. Test-helper note: SQLite JSON columns come back as text through raw SQL, so `tests/review_helpers.py` decodes `value`, `extraction_meta`, `claim_ids` and `resolution` before assertions.

**Rationale:** P4 is the trust boundary; keeping every transition in one deterministic module (with append-only history) makes the ownership rule auditable and guarantees no agent path to `verified` or publication. The allow-list projection is built from `verified` rows only, so rejected and needs-review values can never leak to the public passport.

**Result (2026-11-28):** `cd backend && uv run pytest` → **106 passed** (15 former red tests now green); `uv run ruff check .` clean; `scripts/verify_real_corpus.py` still **PASS** (31 claims, one mass conflict, both gaps, French verbatim, AMB-230 scoping).
**Date:** 2026-11-28. **Supersedes:** none (implements D-016).

## D-018 — Phase 5 red baseline: version pairing, read-only agent tools, impact report, deterministic flip

**Decision:** P5 lands test-first on `phase5/red-unit-tests` (branched from the D-017 commit). No production code is written in this commit; the suite pins the contract the implementation must satisfy:
1. **Version pairing (AT-007):** a changed file whose normalized title matches an ingested document returns `200 {result:"needs_confirmation", matched_documents:[…]}` and creates nothing; only a re-post with `same_logical_document_id` + `confirm_as_new_version=true` inserts `version_no+1` and one `change_events` row in `pending_confirmation`. Re-confirming the same bytes stays `already_ingested` (one version, one event). The new version never mutates the old version, its evidence or its claims.
2. **Fixture story:** `make_supplier_declaration_v2_pdf` writes the revised declaration (20 %) under `revision/` **with the same file name** as v1, because logical identity keys on the normalized title (`specs/document-ingestion.md`); v1 (35 %) and the product spec sheet stay byte-identical so every P3/P4 assertion is unaffected.
3. **Agent surface:** `backend/app/agent/tools.py` exposes `ChangeImpactTools` with exactly `TOOL_NAMES` (the six spec'd tools). The class carries no approve/publish/verify/reject/edit/apply/flip member, and `backend.app.agent` does not export the flip — the deterministic service is `backend/app/change_impact.py:apply_impact_report`. Five tools are proven non-mutating against a snapshot of claims, statuses, history, evidence, `document_versions` and `passport_versions`; `generate_impact_report` writes only `change_events.impact_report`. Return shapes pinned: versions carry `version_id/version_no/sha256/storage_key`; claims carry `id/field_key/value/status/evidence_scope/source_document_version_id/evidence_ids/dependencies` and **no passages** (only `retrieve_evidence` returns verbatim `text` + `locator`); `compare_claims` returns `value_a/value_b/scope_a/scope_b/value_changed/scope_changed/verdict ∈ {changed, unchanged}`.
4. **Report (AT-008–AT-011):** `run_investigation(session, change_event_id)` in `backend/app/agent/graph.py` (bounded by `MAX_ITERATIONS = 6`, one `agent_runs.trace` entry per iteration with `tool` ∈ `TOOL_NAMES` and `input`). The report cites evidence from **both** versions for the changed value, names the verified v1 claim as affected with severity + reason + evidence, keeps applicability `unresolved` (supplier-typical ≠ product composition), lists `unresolved_questions`, and recommends `flip_to_needs_review`. Validation behind `generate_impact_report` rejects (`ValueError`, i.e. Pydantic) unresolvable evidence/claim ids, a missing `unresolved_questions`, an unknown `outcome`, and `budget_exhausted` with no unresolved questions — a guess is never persisted.
5. **Flip (AT-012):** applying the persisted report is a separate deterministic call. It flips `verified → needs_review` only, appends exactly one `claim_status_history` row per flip with the `change_event_id` in the reason, stamps `change_events.affected_claim_ids`, never verifies anything, leaves `rejected`/active claims alone, and is idempotent (a second apply returns `[]` and records nothing). Event status stays `report_ready` until the operator re-decides the affected claims, then `resolved` + `resolved_at`.
6. **Public projection:** the internal preview reports the affected field in `pending.would_leave` immediately; the published snapshot stays immutable; the next gated publish omits the field, discloses it under review, keeps `public_id`, and never leaks the unverified 20 % value.
7. Test helpers live in `tests/change_helpers.py`; the v1-verified + v2-confirmed scenario is built once (`build_version_change`) so every AT observes the same corpus.

**Rationale:** P5 is the differentiator beat *and* the point where agent autonomy meets the ownership rule, so the red baseline has to fix three boundaries before any code exists: which document pair may be investigated (human confirmation), what the agent may touch (read-only tools + one report write), and who flips state (a deterministic service outside `backend/app/agent/`). Encoding them as failing tests keeps the checkpoint mechanically checkable — AT-007–AT-012 go green only when all three hold.

**Status:** red baseline committed; implementation follows on this branch as D-019.
**Date:** 2026-11-28. **Supersedes:** none (extends D-016's actor guard to the tool boundary).

## D-020 — Origin/tariff evidence stated explicitly, with the determination boundary

**Decision:** `docs/origin-and-tariff-evidence.md` records how the existing mechanism answers the North American material-origin question (seven origin fields; per-claim `evidence_scope` product_level/supplier_lot/supplier_typical/unknown; version-pinned verbatim provenance; conflicts and gaps as first-class outputs; human-only verification; gated immutable publication; deterministic change-impact flip), and states the boundary in one place: no rules-of-origin or regional-value-content calculation, no HTS classification determination, no certificate-of-origin generation/signature/filing, no duty computation, no broker or customs integration. `README.md` links the document and carries the one-sentence framing. Numbered D-020 because D-019 is reserved by the Phase 5 implementation entry above.

**Rationale:** the corpus is built around exactly this failure — `AMB_Series_Product_Overview.pdf` advertises a "100% North American supply chain" while mill cert CU-26-0611 records UAE-cast billet for the May-2026 lot, and the origin tracker's melt/cast column is empty — yet no document connected that evidence chain to the tariff question. The mechanism was invisible, and the out-of-scope line read as an absence rather than a deliberate liability boundary. Documentation only: no spec text changed, no code changed, and the recommended origin beat in `specs/overview.md` is left for the spec owner to approve.

**Date:** 2026-11-28. **Supersedes:** none.

## D-019 — Phase 5 implementation: version pairing, agent toolset, impact report, deterministic flip

**Decision:** The D-018 contract is implemented behind four deterministic seams.
1. **Version pairing (`api/routes/documents.py`).** The upload probe compares `normalized(title)` (and the product scope when the operator supplied one); `doc_type`/`counterparty` are still unknown before classification, so they cannot participate at upload time — the documented key is honoured as far as the pipeline knows it. A same-title file with different bytes returns `200 {result:"needs_confirmation", matched_documents:[…]}` and creates **nothing**. Only `same_logical_document_id` + `confirm_as_new_version=true` inserts `version_no+1` and one `change_events` row (`pending_confirmation`, `old_version_id` = the latest prior version). Identical bytes stay `already_ingested` before any matching happens. The bytes/evidence/claims of the superseded version are untouched.
2. **Agent (`backend/app/agent/`).** `tools.py:ChangeImpactTools` holds exactly `TOOL_NAMES`; `search_documents` filters by product scope, excludes internal documents, and never returns passages; `retrieve_evidence` is the only verbatim source. `report.py` defines the Pydantic `ImpactReport` (every documented key required, `outcome ∈ {report_ready, budget_exhausted}`, `iterations_used ≤ MAX_ITERATIONS = 6`, `budget_exhausted` requires `unresolved_questions`) and validates that every cited evidence/claim id resolves before anything is persisted. `graph.py:run_investigation` is a 4-iteration deterministic loop (versions → claims → evidence → report), one `agent_runs.trace` entry per iteration, and it never mutates a claim.
3. **Flip (`backend/app/change_impact.py`, outside the agent package).** `apply_impact_report` collects the report's `affected_claims` plus `flip_to_needs_review` targets, moves **only** `verified` claims to `needs_review`, appends one `claim_status_history` row per flip stamped `{"code":"change_event_impact","change_event_id":…}`, sets `affected_claim_ids`, and is idempotent (a second call flips nothing and records nothing). `reconcile_change_events` resolves an applied event (`report_ready` → `resolved` + `resolved_at`) once every affected claim is `verified | rejected` again; it is invoked from the human-only `approve`/`reject` paths in `review.py`, so no agent call can resolve an event.
4. **Read surface.** `GET /api/change-events` (optional `product_id`) and `GET /api/change-events/{id}` expose status, affected claims, the report and an iteration summary — read-only, per the V0 endpoint list.

**Test-fixture alignment (not a behaviour change):** ten P2-era tests seeded the demo DB (`run_seed`) and then uploaded the *real* generated fixtures. The seed's placeholder documents share the fixtures' normalized titles but carry different bytes, so the (correct) R2 probe answered `needs_confirmation` and those uploads stopped returning 201. The cause is the stand-in documents, not the probe: the tests now create the product directly with `tests.extraction_helpers.create_product` — the convention P3 adopted for exactly this reason — so each test observes only the versions it uploads. No assertion was weakened. The seed itself is unchanged; when `scripts/demo.sh` lands (P7) it should upload the corpus into a DB without the seeded stand-ins, or confirm the pairing explicitly.

**Result (2026-11-28):** `cd backend && uv run pytest` → **128 passed** (22 former red tests green); `uv run ruff check .` → clean; `scripts/verify_real_corpus.py` → **GATE: PASS** (31 claims, one mass conflict, both gaps, French verbatim, AMB-230 scoping).
**Date:** 2026-11-28. **Supersedes:** none (implements D-018).

## D-020 — Reachable budget-exhausted path; the seed no longer fabricates corpus documents

**Decision:** Two corrections to the P5 implementation.
1. **The iteration budget is now real.** `run_investigation` used to run all three reads unconditionally and only *afterwards* decide `budget_exhausted = iteration_budget < 4`, so the branch was unreachable in practice and a run could claim four iterations under a budget of one. The report write is now the final iteration and only the remaining `budget - 1` buys reads (`REQUIRED_READS = 3`); `iteration_budget` is clamped to `1..MAX_ITERATIONS`. A spent budget stops reading and emits `budget_exhausted` with explicit `unresolved_questions`, empty `changed_values`/`affected_claims`/`recommended_actions`, and no claim mutation. `test_budget_exhaustion_reports_open_questions_without_guessing` drives it at `iteration_budget=1` (one trace entry, the report write; verified claim untouched; `apply_impact_report` returns `[]`). This matters because D-006/D-012 authorise cutting the agent budget from 6 to 2 under time pressure — the path has to work, not merely exist. The default run still uses 4 iterations and stays within the V0 limit.
2. **The seed seeds a tenant, not a corpus.** `backend/seed.py` used to fabricate placeholder `document_versions` for `supplier_declaration_v1`, `product_spec_sheet` and `manufacturing_record` with bytes that differ from the generated fixtures. Because logical identity keys on the normalized title, the demo's *first* real corpus upload of each of those files was answered `needs_confirmation` — asking the operator to pair two versions of a document they had uploaded once. The seed now creates only the manufacturer and the product; the corpus is uploaded through `POST /api/documents/upload` and every file becomes version 1 of its own document. `tests/test_seed.py` asserts the seed fabricates no documents and that the first corpus upload after seeding returns `201` with `version_no = 1`. This supersedes the P1 plan clause "`python -m backend.seed` creates manufacturer+product+fixture docs"; that scaffolding predates the real fixtures and is what caused the collision.

**Result (2026-11-28):** `cd backend && uv run pytest` → **130 passed**; `uv run ruff check .` → clean; `scripts/verify_real_corpus.py` → **GATE: PASS**.
**Date:** 2026-11-28. **Supersedes:** the "seed itself is unchanged" note in D-019 and the P1 seed-documents clause of the build plan.

## D-020 — Reachable budget-exhausted path; the seed no longer fabricates corpus documents

**Decision:** Two corrections to the P5 implementation.
1. **The iteration budget is now real.** `run_investigation` used to run all three reads unconditionally and only *afterwards* decide `budget_exhausted = iteration_budget < 4`, so the branch was unreachable in practice and a run could claim four iterations under a budget of one. The report write is now the final iteration and only the remaining `budget - 1` buys reads (`REQUIRED_READS = 3`); `iteration_budget` is clamped to `1..MAX_ITERATIONS`. A spent budget stops reading and emits `budget_exhausted` with explicit `unresolved_questions`, empty `changed_values`/`affected_claims`/`recommended_actions`, and no claim mutation. `test_budget_exhaustion_reports_open_questions_without_guessing` drives it at `iteration_budget=1` (one trace entry, the report write; verified claim untouched; `apply_impact_report` returns `[]`). This matters because D-006/D-012 authorise cutting the agent budget from 6 to 2 under time pressure — the path has to work, not merely exist. The default run still uses 4 iterations and stays within the V0 limit.
2. **The seed seeds a tenant, not a corpus.** `backend/seed.py` used to fabricate placeholder `document_versions` for `supplier_declaration_v1`, `product_spec_sheet` and `manufacturing_record` with bytes that differ from the generated fixtures. Because logical identity keys on the normalized title, the demo's *first* real corpus upload of each of those files was answered `needs_confirmation` — asking the operator to pair two versions of a document they had uploaded once. The seed now creates only the manufacturer and the product; the corpus is uploaded through `POST /api/documents/upload` and every file becomes version 1 of its own document. `tests/test_seed.py` asserts the seed fabricates no documents and that the first corpus upload after seeding returns `201` with `version_no = 1`. This supersedes the P1 plan clause "`python -m backend.seed` creates manufacturer+product+fixture docs"; that scaffolding predates the real fixtures and is what caused the collision.

**Result (2026-11-28):** `cd backend && uv run pytest` → **130 passed**; `uv run ruff check .` → clean; `scripts/verify_real_corpus.py` → **GATE: PASS**.
**Date:** 2026-11-28. **Supersedes:** the "seed itself is unchanged" note in D-019 and the P1 seed-documents clause of the build plan.

## D-021 — `LLM_PROFILE=openrouter` is wired to real structured extraction

**Decision:** The generative provider is no longer a stub. `backend/app/providers/llm.py:OpenRouterLLM` implements the existing `LLMProvider.extract_claims(units, part_number, doc_type)` contract against OpenRouter `/chat/completions` with `response_format: {type: json_schema, strict: true}` over the 25-field DPP set, `temperature: 0`, and `provider.require_parameters: true` so a host that ignores the schema fails the call instead of answering loosely.

1. **Provenance is enforced outside the model.** Each returned claim must cite an `evidence_unit_id` from the units supplied in that request; candidates naming an unknown field or an unsupplied unit are dropped with a warning. The model can propose a value for a passage, never invent a source, and the claim still lands as `extracted`/`needs_review` — approval stays human-only (D-017).
2. **Gaps stay gaps.** `value: null` is coerced to a gap signal (`is_gap=true`), never a claim value.
3. **Outage degrades, it does not stop ingestion.** HTTP/parse failure logs `last_error`, sets `degraded=true`, and falls back to the deterministic extractor for that document (D-004 ladder). `mock` and `off` are untouched; `openrouter` without `OPENROUTER_API_KEY` resolves to `OffLLM` with a warning, never a fabricated client.
4. **Model default:** `qwen/qwen3.8-27b` (`OPENROUTER_MODEL` overrides; owner-selected 2026-11-28 — it advertises structured outputs, so it takes the guarded first attempt with no routing retry). The comparison that informed the choice: Chosen from a measured 2026-10 comparison of cheap models on strict-schema extraction: GPT-6 Luna at `reasoning.effort: none` reached 99.4–99.7% fully-correct records at ~$0.12 per 1,000 documents; Claude Haiku 5.5 was equally accurate at ~$0.24 and is the fallback recommendation when French prose extraction quality matters more than cost; Gemini 3.8 Flash made no errors in that test at roughly 10–20× the price. Wrong values remain the real risk, which is why the deterministic fallback and the human gate stay in place.
5. **Covered by tests** (`tests/test_openrouter_provider.py`): request shape (strict schema, field enum, temperature, require_parameters, units as data), provenance binding, unknown-field/foreign-unit rejection, gap coercion, 5xx and non-JSON fallback, candidate-shape parity with `MockLLM`, glossary parity with `review.FIELD_BLOCKS`, settings resolution, and one end-to-end ingestion through the real pipeline with a mocked transport.

**Rationale:** AGENTS.md requires provider boundaries and no fabricated claims; the demo needed actual model-driven extraction rather than only AI-shaped seams, and the trust boundary must not move. **Supersedes:** D-013 item 1 ("`LLM_PROFILE=openrouter` is not wired in P3").
**Date:** 2026-11-28.

**D-021 addendum (owner-selected model, 2026-11-28):** the default extraction model is **`qwen/qwen3.8-27b`** (`OPENROUTER_MODEL` overrides) and `reasoning` is requested **off** (`OPENROUTER_REASONING_ENABLED=true` to turn it on). Measured on the AMB-230 sample through this provider: reasoning on cost $0.0169 for two evidence units and dropped the `supplier_lot` 0 % / 8.6 kg CO2e row; reasoning off cost $0.0016 and returned the typical *and* lot values with correct scopes. The demo's central beat depends on the per-lot rows, so the cheaper setting is also the more complete one here. The comparison table above is retained because it explains why this model was chosen over Luna/Haiku, not because those measured better.

## D-022 — UI flow story diagram added to the frontend spec

**Decision:** `specs/frontend-specification.md` gains a **UI flow (story)** section: two Mermaid diagrams (the operator/buyer story across `/`, `/evidence`, publish, `/change`, `/passport/{public_id}`, and the publish/re-publish versioning path) plus an eight-step prose walkthrough. The section restates only behaviour already specified in the routes, `specs/overview.md` beat sheet and `docs/decisions-log.md`; it adds no route, endpoint or rule.
**Rationale:** The four route descriptions read as parallel feature lists, so the end-to-end operator story (upload → review → gated publish → buyer → change → re-publish) and the human-only decision points were only recoverable by reading the beat sheet beside the spec. One diagram makes the ownership boundary visible: the agent arrow ends at a report, and the flip/publication arrows are deterministic or human.
**Note (unresolved naming):** `specs/overview.md` beat 3 calls `/evidence` the "Review Center"; the diagram uses the route's spec name (**Evidence Intelligence**, where review actions live) and does not introduce a third name. If the owner prefers "Review Center" as the user-facing label, the frontend spec should adopt it in one place rather than both.
**Date:** 2026-11-28. **Supersedes:** none (documentation only).

## D-023 — Storyline diagram added to the overview beat sheet

**Decision:** `specs/overview.md` gains a **Storyline (visual)** section between the demo beat sheet and the acceptance trace: a role table (operator / buyer / supplier / Change Impact Agent — wants vs. obstacle), a Mermaid `timeline` of the six acts, and a six-line story spine (`flowchart LR`). It restates the beat sheet's beats and the facts already established by D-007/D-020 (1.24 vs 1.42 kg, supplier-typical 30 %, rev2026-05 per-lot rule, lot 26-0611 at 0 % / 8.6 kg CO2e per kg, UAE-cast billet per CU-26-0611).
**Rationale:** The beat sheet is a shot list; it does not say what the story is *about* or where it turns. The arc names the conflict (a draft value with no other document behind it, then an applicability change) and keeps the ownership boundary visible — the agent's line ends at a report, and the flip/publication are deterministic or human.
**Constraint honoured:** roles only, no invented people, names, quotes or evidence; every value in the diagram appears in an existing spec or audit entry.
**Date:** 2026-11-28. **Supersedes:** none (documentation only).

## D-022 — Recycled content is normalized to percent on every extraction path

**Date:** 2026-11-28. **Supersedes:** nothing; completes D-021.

**Decision:** `recycled_content` is normalized by deterministic code, not by the model. `normalize_recycled_content` in `ingestion/extraction.py` (a bare fraction ≤ 1 with no `%` in its source text is a proportion, so `0.3` → `30`) is now called by both the rule extractor and `OpenRouterLLM._candidates`, which also forces `unit = "%"`.

**Rationale:** the LLM path bypassed the rule extractor's normalization, so the DPP draft's `0.3` became a claim of `0.3 %` and raised a conflict against the fiche's `30 %`. Percent semantics are deterministic validation, which policy §7 keeps out of the LLM.

**Measured (six real AMB-230 documents, `qwen/qwen3.8-27b`, reasoning off, $0.0166 total):** before the fix the model run produced 5 conflict rows; after it, `recycled_content` no longer conflicts and both sources agree on `30`. Five conflict rows remain on `manufacturer`, `filler_metal`, `hs_code`, `manufacturing_site` and `supplier_site` — all cross-document representation variants (`ER4043` vs `TIG rod ER4043`, `7616.99` vs `7616.99 (suggested)`, `Stratford, ON` vs `Stratford, Ontario`, `Québec` vs `Canada (Québec)`, plus `Alumarel inc.` mis-read as the product manufacturer). Only `net_mass_kg` is a real disagreement; the others are cosmetic and would be removed by canonicalizing one claim per field before conflict detection, which is **not** implemented and needs an owner decision because it changes what the review queue shows.

## D-024 — Demo corpus is seven documents, not eight; pairing and runbook corrections

**Decision:** The demo upload list is the **seven** corpus documents that exist under `Avonbrook/`: `AMB-230_Product_Spec_Sheet.pdf`, `AMB-230-D01_RevA.pdf`, `AMB_Series_Engineering_BOMs_2026.xlsx`, `Fiche_technique_6061-T6_rev2025.pdf`, `Certificat_usine_CU-25-0187.pdf`, `DPP_Data_Draft_AMB-230_Paul.xlsx`, `AMB_Series_Product_Overview.pdf`, plus one parked noise file. `specs/overview.md` beat 1 and the storyline now say seven; the earlier "eight" counted a mock product webpage that has no file in the corpus (`seed/` contains only the manifest — `seed/mock-site/amb-230.html` was never created). `docs/demo-runbook.md` records the exact order, the operator path and what each step actually produces.

**Checks that produced the correction (rehearsed on throwaway DBs, `LLM_PROFILE=mock`, no remote provider configured):** all seven upload `201` and reach `complete`; 33 claims; two open conflicts (`net_mass_kg` 1.24 vs 1.42, and `country_of_metal_cast` — the second only appears because CU-25-0187 is in the demo list, not the six-document gate); gaps `carbon_footprint_per_part`, `substances_of_concern`; four block approvals give 16 % completeness and open the gate; publish returns v1; the public projection, disclosures and `qr.png` (802 bytes, `image/png`) serve as specified.

**Two behaviour findings the runbook now states plainly, no code changed:**
1. **Noise candidates are not equal.** `Quillmont_Promo_Flyer.pdf`, `Parking_lot_memo.docx` and `HTX90_pricelist_2019.xlsx` classify `relevant` and ingest; `Fantasy_Hockey_Pool_2025-26.xlsx`, `Holiday_Party_2025.eml` and `Lunch_order_Friday.eml` classify `noise` and park with `no product-relevant content detected`. The demo uses the pool spreadsheet.
2. **The real revision cannot pair on its own.** Logical identity keys on `normalized(title)` = `Path(filename).stem`, and the real pair differs (`…_rev2025` vs `…_rev2026-05`). A plain upload of the revision creates a *new* document with no change event; the demo must pass `same_logical_document_id` + `confirm_as_new_version=true`. The `/api/*` surface has no `title_hint` parameter, so the API-spec's optional parameter is not implemented.

**Known gap carried forward (not fixed here):** the revised fiche's flat lot table is mis-extracted — the lot number `26-0611` becomes `carbon_footprint_per_kg = 26`, no `supplier_lot` recycled-content claim is produced, and the agent therefore reports a bogus value change on the carbon field while still raising the correct applicability question. The 0 % / 8.6 kg CO2e/kg lot rows are present verbatim in the evidence unit. The flip also only moves `verified` claims (so the carbon claim must be approved in Act 3, or `apply_impact_report` returns `[]`), and `gap_disclosures` lists every active field as "under review" (17 entries).

**Rationale:** a runbook that promised an eighth document, a silent version pairing or an extracted 0 % lot row would fail on stage. The count is now the corpus's count, and the runbook separates what the platform produced from what the document says.
**Date:** 2026-11-28. **Supersedes:** the eight-document phrasing in `specs/overview.md` beat 1, the storyline and D-023's "eight documents" spine line.

## D-025 — Per-lot environmental tables extract as lot-scoped claims

**Decision:** The deterministic extractor now reads flattened per-lot tables instead of treating their header rows as scalar values.
1. **Extraction (`backend/app/ingestion/extraction.py`).** A `Numéro de lot` / `Lot number` header followed by `lot id` / `recycled %` / `carbon kg CO2e/kg` triplets yields one `supplier_lot` claim per row per field, in document order, with the verbatim row as `raw_value` and the lot id in `extraction_meta.lot`. A table's later rows are recognised by position, so rows two and three need no repeated header. The table's span is consumed by the lot reader, so header labels never produce a field value. Offsets are computed on the original text (the normalized view drops combining marks and would shift slices).
2. **Claim identity (`extract_candidates`).** Dedupe key is `(field_key, value, lot, evidence_id)`: a lot row that happens to equal the supplier-typical percentage is its own fact, while generic duplicates of one field/value/passage still collapse (first match wins, most qualified scope first) so a passage cannot yield both a typical and a product-level claim.
3. **Conflict rule (`linking.is_conflict_comparable`).** `supplier_lot` claims are never conflict-comparable: they describe different batches of one field. A per-lot table therefore creates no `claim_conflicts`; the applicability question belongs to the change-impact report.
4. **Agent diff (`agent/graph._diff`).** A multiple-lot revision affects one verified claim once: `changed_values` and `affected_claims` are keyed by the superseded claim id, so three lot rows produce one change entry (30 → 0) and one affected claim, not three duplicates.
5. **Public projection (`review.build_projection`).** A verified `supplier_lot` field publishes only with a mandatory `"supplier-lot value"` disclosure (spec: `specs/claim-lifecycle.md` applicability rule 4). Without it, approving a batch value would read as the product's composition.

**Evidence (real corpus, throwaway DB, `LLM_PROFILE=mock`, no remote provider configured):** the revised fiche yields `recycled_content` `0` / `carbon_footprint_per_kg` `8.6` for lot `26-0611` (and 30/2.1 for `26-0204`, 35/1.9 for `26-0877`), all scope `supplier_lot`; no `26` value anywhere; no `recycled_content` conflict; 33 claims before the revision, 42 after. The report states `recycled_content` 30 (supplier_typical) → 0 (supplier_lot) and carbon 2.1 → 8.6, raises the applicability question as unresolved, and names the two verified claims as affected. `apply_impact_report` flips `[22, 24]`, the preview lists both fields under `would_leave`, and the publish gate then refuses with `publish gate: block Sustainability has no verified claim`. Approving the lot 26-0611 0 % claim resolves the change event and republication v2 serves `recycled_content: 0` with `status_disclosures: ["supplier-lot value"]` behind the same `public_id`.

**Demo consequence (runbook updated):** the change beat now needs one operator approval between the flip and the republish — the block is empty by design. `docs/demo-runbook.md` §7.3/§7.4/§8 are rewritten around what the platform now produces, and the "lot table not extracted" gap is removed from §11.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **150 passed** (4 new tests in `tests/test_lot_table_extraction.py`); `uv run ruff check .` → clean; `scripts/verify_real_corpus.py` → **GATE: PASS** (31 claims, unchanged); rehearsal → **PASS**.
**Date:** 2026-11-28. **Supersedes:** the "Known gap carried forward" paragraph in D-024 and runbook §11 item 3.

## D-026 — Evidence reconciliation + deterministic calculation engine (V0)

**Decision:** Add an evidence-driven reconciliation workflow and a fully deterministic calculation engine to V0 (owner-confirmed 2026-11-28, before the Sun 12:00 cutoff). Existing decisions are preserved: AGENTS.md #9, D-005 (25-field denominator + publish gate unchanged), D-006 (cut order), D-010 (Standard RAG default), human-only approval/publication.

1. **Reconciliation taxonomy (new `reconciliation_assessments`, append-only).** Every new claim is compared against existing active claims for the same `field_key` (skipping multi-valued fields and `supplier_lot` rows). Deterministic classification ∈ `new | correction | typo | duplicate | superseding | contradiction | insufficient`. Rules: insufficient support → `insufficient`; equal canonical value → `duplicate`; existing draft/manual → `correction`; same digit multiset in a different order → `typo`; higher-reliability or genuinely newer source → `superseding`; otherwise → `contradiction`. Equal-reliability formal documents with no date difference are a **contradiction, not a supersession** (ingestion order never makes a document authoritative). The LLM only supplies the explanation string when `LLM_PROFILE!=off`; the class and every state change are deterministic. Old claims/documents are never deleted; a newer value is only *proposed*.
2. **Calculation engine (`backend/app/calculations.py`, new; no network, no LLM arithmetic).** Results are pure functions of verified claim values. Formulas: `carbon_footprint_per_part` (`cfp-v1`) = `carbon_footprint_per_kg` × `net_mass_kg` — the only **passport-visible** calculated field (replaces the `[TBD]` gap, disclosed "estimated (calculated)"); `material_purchase_cost` (`mpc-v1`) = Σ(quantity × unit_price) normalized to CAD — **internal-only**; `sourcing_by_country_pct` (`sbc-v1`) = per-country share of purchase value — **internal-only**; `composition` (`comp-norm-v1`) normalization — cut-first. A recompute inserts a new `calculations` row and stamps the prior approved row `superseded`; the passport reads only `approved` rows, so the latest calculation is never confused with the latest approved one. All inputs are verified → auto-approved (`system:deterministic`); a composition that does not sum to 100 is stored `conflict` for human review, never silently chosen.
3. **Calculation inputs are claims.** Internal field keys (`material_name`, `material_quantity`, `material_unit_price`, `material_currency`, `material_country`) are entered through the manual-entry path with an evidence link to the real invoice/workbook unit. They keep full provenance, are never in the 25-field denominator, and never appear in the public projection. This keeps the P3 extraction path and `scripts/verify_real_corpus.py` untouched (no new extraction rules, no claim-count drift).
4. **5-action approval (new `approval_records`, append-only).** `accept` (approve) · `override` (manual value + verify in one act) · `reject` (reason required) · `request_evidence` (stays needs_review + `needs_evidence` flag) · `defer` (stays needs_review). Every action writes an audit row: activity, actor, human_name, decision, previous/proposed/final value, reason, evidence_ids, calculation_ids, claim_id. Existing `claim_status_history` is still appended. Actor guard extended: agent/llm/model/ai/bot → 403 on claim and calculation approval.
5. **Passport disclosure classes.** The public payload gains `disclosure_classes` per field ∈ `verified | supplier-declared | estimated | unknown` and an "estimated (calculated)" status disclosure. Internal cost/sourcing never public (AT-032).
6. **Demo corpus.** The five real cost documents (`Factura_VAL-A-2291.pdf`, `BAY-33019.pdf`, `JVT-CI-26014.pdf`, `QIS-INV-57731.pdf`, `AMB_Series_Costing_2026.xlsx`) join the demo allow-list for the calculation beat; the strict P3 `verify_real_corpus.py` gate stays at its six extraction documents (the calculation engine is covered by AT-025…AT-032, not by the extraction gate).
7. **Cut order (new work, on top of D-006):** must-have = engine + carbon per part + purchase cost + sourcing % + composition + currency/unit + recalc + audit + 5-action approval + reconciliation. Cut-first = advanced environmental calcs beyond per-part carbon → advanced composition normalization → nonessential calc UI polish. Purchase cost and sourcing % are never cut.

**Rationale:** the owner requires an evidence-reconciliation + calculation V0; the smallest reliable slice keeps extraction/denominator/gate stable, makes every number reproducible from verified claims, and preserves the human-only trust boundary. **Supersedes:** D-024's seven-document demo list (now extended for the calculation beat).
**Numbering:** first recorded as D-025 while the per-lot extraction decision (`D-025 — Per-lot environmental tables…`) already held that id; renumbered D-026 so every decision id is unique.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **163 passed**; `uv run ruff check .` → clean; `cd frontend && npm run lint && npm run build` → clean (routes `/` and `/evidence`); `scripts/verify_real_corpus.py` → **GATE: PASS** (31 claims, unchanged); `scripts/demo.sh` → **DEMO: PASS** twice consecutively, and **DEMO: PASS** with `LLM_PROFILE=off` and no remote provider configured. `scripts/demo.sh` is new: the one-command rehearsal that README/AGENTS/specs already promised had never been written, so "demo twice" was not executable before this. It drives upload → process → gate refusal → approvals → reconciliation → calculations → publish → five-action audit through the real API on a throwaway database, and switches to the manual-entry degraded path when `LLM_PROFILE=off`. The operator UI is the new `/evidence` page (Reconciliation + Calculation panels, internal cost/sourcing marked "internal — never public"); it was type-checked and built, not visually reviewed. `/change` and `/passport/{public_id}` remain API-only.
**Date:** 2026-11-28.

## D-027 — External web research via Nimbleway WebRouter is an optional evidence layer, never a decision layer

**Decision:** Add a dedicated `WebResearchService` (`backend/app/research/`) that acquires public regulation, rules-of-origin, tariff, environmental and DPP sources through **Nimbleway WebRouter**, and persists each page as provenance-stamped evidence. Deliberately narrow:

1. **Profile gate.** `WEB_RESEARCH_PROFILE=off|webrouter` (default `off`). Under `off` the `web_router` package is **never imported**, no client is constructed and no remote call is attempted; `POST /api/research` answers `result="provider_off"` (`test_off_profile_imports_no_web_router` asserts `"web_router" not in sys.modules`). Under `webrouter`, a missing/unbuildable package logs a warning and falls back to `off` — the API always boots.
2. **Contract verified, not guessed.** Checked against the installed `webrouter` 0.16.0 and its official docs (`docs.webrouter.net`): `WebRouter(provider="auto")`, `search(query, *, max_results, timeout, data_apis=False)` → `results[].{url,title,description,content}`, `extract(urls, *, format="markdown", timeout, data_apis=False)` → `documents[].{url,title,content,format,published_date}` + `failures[].{url,error,kind}`, failures derive from `WebRouterError`. The adapter maps `WebRouterError` → `ResearchProviderError`; nothing about endpoint, auth or schema is invented. `data_apis=False` is passed because this layer acquires web pages, not vendor data APIs.
3. **Evidence, never decisions.** Acquired pages become ordinary `documents` (`doc_type="web_research"`, `counterparty`=host, `relevance="external"`), `document_versions` (`sha256` of the fetched bytes, `text/markdown`, `ingest_status="complete"`, stored under `research/`) and `evidence` (`locator_type="web"` carrying url/host/title/retrieved_at/provider/topic/query/content_format/content_sha256/chunk plus char offsets and `unit_hash`). The service writes **no** claim, approval, status history or passport row; the test asserts `claims = passport_versions = claim_status_history = 0` after a successful run. The human path is unchanged: read the evidence → manual claim entry citing the evidence unit → approve → publish (policy 6/7, AT-016).
4. **Verbatim provenance + dedupe.** `iter_chunks()` cuts at paragraph boundaries, never rewrites text, and `content[char_start:char_end] == text` holds (test-asserted, default 4000 chars). Identical content already ingested (same `sha256`) is reused (`reused=true`) rather than duplicated. New units are indexed into BM25+Chroma with the ingestion worker's metadata shape, so `GET /api/search?doc_type=web_research` works through Standard RAG.
5. **Degradation ladder.** Extract fails → the search snippet/content is stored (`content_source="search"`) and the failure is reported; search fails → `provider_error` recorded on `research_runs` with zero documents; empty page text → `skipped`. Nothing is ever padded with invented sources.
6. **Boundary unchanged.** No origin/RVC/HTS/duty determination, no certificate generation or filing, no customs/broker integration (`specs/overview.md`, `docs/origin-and-tariff-evidence.md`). Research brings back source text for a human; it decides nothing. New spec: `specs/web-research.md`; schema entry: `research_runs` (`specs/database-schema.md`, append-only audit of query/provider/status/acquired versions).
7. **Dependency and floor.** `webrouter>=0.1` (resolved 0.16.0) requires Python ≥3.11, so `requires-python` moves `>=3.10` → `>=3.11`. That raised ruff's inferred target to py311, which flagged five pre-existing `datetime.timezone.utc` uses (UP017); fixed mechanically to `datetime.UTC` with no behaviour change so `uv run ruff check .` stays clean.
8. **Env.** `WEB_RESEARCH_PROFILE`, `WEB_RESEARCH_MAX_RESULTS` (clamped 1–20), `WEB_RESEARCH_TIMEOUT_SECONDS`, `WEB_RESEARCH_CHUNK_CHARS`. `NIMBLE_API_KEY` appears in `.env.example` as a name only: the `webrouter` package reads it from the environment itself, it is never a `Settings` field, never logged, and is optional because WebRouter's base install searches and extracts on its keyless tiers.
9. **Endpoint surface.** `POST /api/research` (`{query, product_id?, topic?, max_results?}` → `result ∈ ok|no_results|provider_off|provider_error`, sources, failures, created/reused counts) and `GET /api/research` (run history). Internal operator surface only — never in the public passport URL space.

**Rationale:** the platform could cite its own documents but had no way to bring in the regulation those documents are judged against. WebRouter gives one typed seam over search+extract without locking the project to a single vendor. The layer is built so that it cannot move the trust boundary: it is off by default, it degrades to "no results" instead of guessing, and its output is evidence a human must still approve.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **175 passed**; `uv run ruff check .` → clean; `webrouter` 0.16.0 imports and `WebRouterResearchProvider` constructs without a key (no network call made in tests — the adapter contract test injects a fake `web_router` module).

**Live verification (2026-11-28, `WEB_RESEARCH_PROFILE=webrouter`, no provider keys — WebRouter's keyless tier):** real query *"CBAM embedded emissions aluminium importer obligations"* returned 3 pages, all acquired via `extract` (`content_source="extract"`) with the answering backend recorded per page (`jina`): `www.cbamjournal.com` (20 units), `akivastratiq.com` (4), `envify.ai` (2) — 26 evidence units, `document_versions.sha256` equal to the fetched bytes, locators carrying the URL/retrieval timestamp/answering provider/query, verbatim char offsets holding, `claims = 0`, run `status="ok"`. The first run exposed a fidelity bug this fixed: the audit row recorded the adapter name (`webrouter`) instead of the backend that answered, so `ResearchRun.provider` now takes the answering backend from the search results (`jina`), falling back to the adapter name only when nothing answered.

**Not verified:** a named paid backend (Nimble/Tavily/Exa) with a real key — the run above used the keyless tier; the operator UI has no research panel yet — the endpoints are API-only.
**Date:** 2026-11-28. **Supersedes:** none.

## D-028 — Operator research panel and selectable research backend

**Decision:** D-027 shipped API-only endpoints and an `auto`-routed provider. Two follow-ups close that gap.

1. **`/research` operator panel (`frontend/app/research/page.tsx`).** The endpoints stay the only surface; the page holds no rules. It posts `{query, topic, max_results, provider, product_id}` and renders: the status badge (`ok | no_results | provider_off | provider_error`) with a per-status note (`provider_error` reads "nothing was invented in its place"), the backend that answered with `(requested …)` when the pin held differently, run id and retrieval clock, source cards (linked title, host, retrieval timestamp, `content_source`/format, evidence-unit count, document/version ids, truncated content SHA-256 with the full value on hover, evidence ids, `reused` badge), per-URL failures, skipped empty pages, and a recent-runs table. It states the boundary inline (research never creates or approves a claim) and is linked from `/` but never from the public passport. Documented in `specs/frontend-specification.md`.
2. **Backend selection.** `WEB_RESEARCH_PROVIDER` (default `auto`) sets the deployment default and `POST /api/research`'s `provider` field overrides it per run; the adapter passes it to **both** `search()` and `extract()`. Every run now records two separate facts: `requested_provider` (the pin, or `auto`) and `provider` (who actually answered) — the schema gains `research_runs.requested_provider`.
3. **The selectable set is computed, not guessed.** `selectable_backends(settings)` intersects, per leg, what WebRouter *can* do with what it is *configured* to do — `(available_providers ∩ configured_providers) ∩ (available_extract_providers ∩ configured_extract_providers)` — then always adds `auto`. `GET /api/research` returns that list; a pin outside it is `400` before any call is made, and an unusable env pin logs a startup warning naming the selectable set. Under the off profile the list is empty, which keeps `web_router` unimported.

**Finding that shaped item 3 (measured, not assumed):** WebRouter's **keyless tiers are reachable only through `auto`, never by name.** Naming a backend without its key raises `ConfigurationError: No API key for provider 'nimble'`. With no keys configured the only pinnable backend is therefore `auto`; adding `NIMBLE_API_KEY` makes `nimble` appear in the list. The panel's selector falls back to `auto` when the configured default is not selectable, so an unusable pin can never be submitted from the UI.

**Live verification (2026-11-28, `webrouter` 0.16.0, no provider keys):** selectable = `['auto']`; an `auto` run returned `ok`, answered by `nimble`, 2 sources; a run pinned to unconfigured `nimble` returned `provider_error` with `requested_provider="nimble"`, `provider="webrouter"`, 0 sources and the exact `NIMBLE_API_KEY` remedy; with `NIMBLE_API_KEY` present (dummy value, used only to read the list) the selectable set became `['auto', 'nimble']`.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **180 passed**; `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean, `/research` in the route table (3.91 kB). Not verified: a pinned run actually **served** by a keyed backend (no provider key is available in this environment — the selection path, the pin plumbing and the failure path are verified, the keyed success path is not); the panel was type-checked and built, and served by `next dev` for review, but not visually inspected.
**Date:** 2026-11-28. **Supersedes:** none (extends D-027).

**Addendum (2026-11-28, found by exercising the panel):** two defects the API-only tests could not see.
1. **CORS blocked the panel on the `127.0.0.1` spelling.** `PUBLIC_BASE_URL` names one origin, but a browser treats `http://localhost:3000` and `http://127.0.0.1:3000` as different origins, so opening the dashboard on the other spelling failed preflight (`No 'Access-Control-Allow-Origin'` → "Failed to fetch"). `main.cors_origins()` now aliases the three loopback spellings and leaves any non-loopback origin exactly as configured (`test_cors_origins_alias_loopback_spellings_only`). The same latent bug affected `/evidence`.
2. **Unreadable extracted titles.** One EU factsheet arrived with a broken-charset title (mojibake) from the backend's PDF extract. The card now falls back to the host for **display only**; the stored title, SHA-256 and offsets stay exactly as received. Provenance is never rewritten, only not rendered as garbage.

**Amended (2026-11-28):** `requested_provider` now records the **effective pin** — the per-run `provider` argument if one was passed, otherwise `WEB_RESEARCH_PROVIDER` — and `auto` appears only when that genuinely is the configured default. `WebResearchService` takes `default_provider` (wired from settings), so a caller that passes nothing (an internal tool, a script, a future agent read) still gets a truthful audit row instead of a blanket `auto`. The pin is applied to both legs either way. Covered by `test_default_pinned_provider_is_recorded_when_none_is_passed`.

## D-029 — Research sources become claims one click at a time; external research cannot carry a passport block

**Decision:** The research layer now feeds the review path without weakening it.

1. **Claim from a source.** `backend/app/research/claims.py:create_claim_from_source` + `POST /api/research/sources/{evidence_id}/claims`. The unit must belong to a `web_research` document with a `web` locator (`409` otherwise — internal passages are cited through the normal claim flow); the service then calls the existing deterministic `review.manual_entry`, so the claim is `needs_review` with the evidence link (`supports`, `assessed_by=operator`) and approval stays human-only. `extraction_meta` records `source_class="external_research"` plus `source_url`/`host`/`retrieved_at`/`sha256`. The **value is supplied by the operator** — the layer supplies provenance, never product facts.
2. **Publish gate.** `review.publish_passport` now checks each block twice: ≥1 verified claim, and not all of them external-only. `review.external_only_claim_ids` resolves a claim's evidence links to their documents; a claim is external-only when it cites at least one unit and every cited unit belongs to a `web_research` document. Claims with no evidence link (operator assertions) are unaffected, and the check is **per block**, so adding an internal claim for Identity moves the refusal to Materials rather than passing the gate. Message: `publish gate: block <Name> is supported only by external research; link at least one verified claim to an internal document`.
3. **UI.** Every source card on `/research` carries an inline form (field, value, scope) with one submit button; success reports the created claim id and links to `/evidence`.

**Rationale:** D-028's follow-up analysis put these two together because either alone is unsafe. A citation button without the gate would let a quoted regulation satisfy completeness — provenance inflation of exactly the kind the platform exists to prevent — while the gate without the button would refuse the operator with no way to cite what they are relying on. Both are deterministic; neither adds an agent path.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **186 passed** (4 new); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean (`/research` 4.67 kB). Verified through the live panel: a real research run's source card created a `needs_review` claim citing that unit, and the gate refused an all-external passport with the block-specific message.
**Date:** 2026-11-28. **Supersedes:** none (extends D-027/D-028).

## D-030 — A claim cites the passage the operator read, and the gate is visible before publish

**Decision:** Two corrections to the D-029 slice, both about not letting a citation mean the wrong thing.

1. **The cited unit is chosen, not implied.** `POST /api/research` now returns `evidence_units` per source (`{id, chunk, snippet, char_start, char_end}`; snippet = the stored passage's whitespace-normalised opening, 160 chars, `…` when longer — never paraphrased). The `/research` card has a "passage you read" picker over those units, starts with **no** selection, and refuses to submit without one. The client-side `evidence_ids[0]` shortcut is gone: citing the first chunk of a 109-unit PDF was a provenance error the endpoint never required.
2. **The gate is previewed where the operator decides.** `review.publish_gate_report(session, product_id)` is now the single implementation: `publish_passport` raises its first blocking entry, and `GET /api/products/{id}` returns the same report as `publish_gate` (`ready`, `blocking_blocks`, per block `{verified, external_only, internal, passes, reason}`). `/evidence` renders it as "Publish readiness" — verified/total, external-only and internal counts, and a `would publish | would block publish` chip carrying the gate's own sentence. The report and the gate cannot drift because they are the same function.

**Rationale:** A one-click citation that silently picks the first chunk attaches the right URL to the wrong sentence, which is worse than no citation: it looks verified. And a gate that only speaks after the operator presses Publish spends a human decision to learn something the completeness view already knew.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **189 passed** (3 new); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Verified live on the panel: the passage picker listed each unit's snippet (`#149 · chunk 1`, `#150 · chunk 2`, …), a claim created from unit 150 linked exactly that unit while 149 was the document's first, and `/evidence` listed all four blocks as `would block publish` with the gate's own reason sentence.
**Date:** 2026-11-28. **Supersedes:** none (extends D-029).

## D-031 — Uncited claims are not internal support, and the review view shows what was cited

**Decision:** Two corrections to the review surface opened by D-030.

1. **Split `uncited` out of `internal`.** `review.claim_evidence_classes` classifies each verified claim as `internal` (cites at least one non-research evidence unit), `external_only` (cites evidence, all of it research) or `uncited` (cites nothing — a bare operator assertion). `publish_gate_report` now reports `{verified, external_only, internal, uncited, passes, reason}`; `internal = verified - external_only` was overstating support, because a manual claim entered without a citation counted as internal evidence. Gate semantics are unchanged: a block is refused only when *every* verified claim is external-only, so uncited claims still pass (as they always have) — the report just stops calling them internal.
2. **Show the citation.** `GET /api/products/{id}/claims` carries `evidence_previews` per claim (`evidence_id`, verbatim opening snippet of the cited unit, `host`, `url`, `doc_type`, `external_research`); `/evidence` lists research-sourced claims with the source host (linked) and the cited passage as a verbatim quote, so a reviewer sees which page and which sentence the claim rests on.

**Observation (unfixed, recorded):** some sources arrive from the provider as undecoded file bytes rather than extracted text (observed on an EU CBAM PDF whose units begin `%PDF-1.6 … /FlateDecode`). The snippet is shown exactly as stored — provenance is never rewritten — with a label saying it looks like undecoded bytes and should be checked against the page. The ingestion side of that is a separate defect in the research layer's content handling, not hidden by this view.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **190 passed** (1 new); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Verified live: a bare verified `hs_code` claim reported `internal 0 / uncited 1` and Origin showed `1 external-only · 1 uncited` with "would publish", while Identity, Materials and Sustainability stayed `would block publish`; `/evidence` rendered the research-sourced claims with host and verbatim snippet.
**Date:** 2026-11-28. **Supersedes:** none (extends D-030).

## D-032 — Phase 6 red baseline: grounded-answer endpoint (`POST /api/ask`) and the frontend contract

**Decision:** P6 lands test-first on `phase6/red-unit-tests` (branched from the D-031 commit). No production code is written in this commit; the suite pins what the implementation must satisfy.
1. **`POST /api/ask` (R16, `specs/api-specification.md`).** `{product_id, question, doc_type?, top_k?}` → Standard RAG retrieval → StandardReranker → token-budget ContextSelector → provider answer. Response `{answer, result, evidence, citations, stripped_citations, provider, provider_status}`; `evidence` rows keep the `GET /api/search` shape (`evidence_id, locator, preview, document_id, version_no`) so citation chips and the search panel name the same units; `result ∈ {ok, provider_off}`; every entry of `citations` is an `evidence_id` of the selected context.
2. **Grounded, not decorative.** A MockLLM answer is built from the retrieved passages (the test asserts the answer reflects the retrieved `recycl` text) and carries at least one citation — an answer with no citation is not grounded.
3. **Deterministic citation guard.** A provider citing an evidence id outside the selected context set (marker `[evidence:<id>]` in the text and/or `cited_evidence_ids`) has that id removed from the answer and reported in `stripped_citations`; the server never passes a fabricated citation to the operator. The provider contract is therefore `answer(question, units) -> {answer, cited_evidence_ids}`, which `MockLLM`, `OpenRouterLLM` and `OffLLM` all satisfy.
4. **Search parity under `LLM_PROFILE=off`:** `answer: null`, `result: "provider_off"`, `provider: "off"`, `citations: []`, and `evidence` still the retrieval results — the Ask box degrades to "what the corpus says" rather than disappearing (degraded-mode parity, R12).
5. **Frontend contract (P6 has no JavaScript test runner).** Pinned on the route files, the way `tests/test_repo_skeleton.py` pins the skeleton: `/change` reads `GET /api/change-events` and renders both the iteration trace (`iterations`) and the report (`impact_report`); `/passport/[public_id]` calls only `/api/passport/{public_id}` and has no client path to `/api/claims`, `/api/products`, `/api/search` or `/api/change-events` (AT-015 at the client edge); `/` renders the processing strip (`ingest_status`) and the Ask box through `lib/api.ts` `api.ask(`, and handles `provider_off`.

**Rationale:** P6 is where the backend seams become something an operator can actually run, so the two things that must not drift are what a grounded answer may cite and what the public page may call. Both are cheap to pin as failing tests now and expensive to discover later; `/api/ask` is also D-012's cut-first item, and a red contract makes its scope explicit before the deadline forces a cut. The route-file assertions mirror `test_repo_skeleton.py` because P6 ships no JS test runner — they pin presence and call targets, not styling.

**Status:** red baseline committed (`6 failed`: three `/api/ask` contract tests, three frontend-contract tests); implementation follows on this branch as D-033.
**Date:** 2026-11-28. **Supersedes:** none.

## D-033 — Phase 6 implementation: grounded answers over Standard RAG, and the remaining two experiences

**Decision:** The D-032 contract is implemented.
1. **`/api/ask`.** `backend/app/answer.py` owns the flow (product check → `retrieval.pipeline.search` with `apply_context=True`, i.e. the same ContextSelector and `RAG_CONTEXT_TOKEN_BUDGET` the retrieval path uses, so the answer context and the search view cannot drift → provider answer → citation guard); `backend/app/api/routes/ask.py` is a thin route. The response adds the contract's `citations` and `stripped_citations` to the spec's keys, and `result` gains `no_results` for an empty corpus.
2. **Provider seam.** `answer(question, units)` on all three: `MockLLM` quotes the best-supported whole unit with `[evidence:<id>]` (like `mock` extraction, no generation at all); `OffLLM` returns nothing and `available=False` makes the endpoint answer with search parity; `OpenRouterLLM` writes prose over bounded data blocks (temperature 0, reasoning off, `<evidence_units>` fencing, citation ids parsed from the returned text) and on any outage logs, sets `degraded` and returns the deterministic excerpt — the D-004/D-021 precedent that an outage degrades rather than fails.
3. **Citation guard.** Any `[evidence:<id>]` naming an id outside the selected context is removed from the answer text and reported; ids the provider claims in `cited_evidence_ids` are filtered identically. `citations` is the intersection with the context, never the provider's own list, so a hallucinated citation cannot reach the operator even if the prompt rules are ignored.
4. **Frontend.** `/` gains the product card (completeness, per-block counts, publish-gate chip), the processing strip (polls `GET /api/documents` every 2 s while any version is non-terminal, stops when every version is terminal, parked/privacy rows visible with their reason) and the Ask box (answer, citation chips, evidence previews, `provider_off` search-parity view, and an explicit note when fabricated citations were stripped). `/change` renders event list → `agent_run.iterations` trace → `impact_report` (changed values, affected claims, applicability, uncertainties, unresolved questions, recommended actions), with every evidence id linking to `/evidence`. `/passport/[public_id]` is a client shell plus exactly one `GET /api/passport/{public_id}` fetch (verified values, unit, disclosure chips, completeness, X-Ray toggle over the projection's own disclosure classes and under-review list). `lib/api.ts` gained `documents`, `ask`, `changeEvents` and their types.
5. **Deliberate omissions, recorded rather than faked.** `GET /api/dashboard` is still unimplemented, so `provider_status` is surfaced where it genuinely exists (the ask response) instead of being invented globally. The passport X-Ray shows the published projection's disclosure classes and under-review list rather than document titles: the published payload carries no source names, and the public page must not fetch internal endpoints to obtain them (AT-015).

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **196 passed** (the six former red tests green); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean (`/` 4.19 kB, `/change` 3.73 kB, `/passport/[public_id]` 2.48 kB).
**Date:** 2026-11-28. **Supersedes:** none (implements D-032).

## D-034 — Phase 6 follow-ups closed: `GET /api/dashboard`, X-Ray source summaries, and three defects the browser found

**Decision:** The two omissions D-033 recorded are filled, and three defects found by driving the running app are fixed.
1. **`GET /api/dashboard`** (`backend/app/api/routes/dashboard.py`). A convenience composition of the surfaces the workspace already renders: per-product summary from the same `review.completeness_summary` the products endpoint uses, processing activity counted from `document_versions` (`documents`, `versions`, `pending_versions`, `by_status`, `failed`, `parked`), `open_conflicts`, `unpublishable_blocks`, and `provider_status` reporting the profiles that are **answering** — the active LLM provider's name and the judge mapped to `rulegrader`, with no fallback warning (D-042: there is no Jev profile to fall back from). `/` reads it for the provider line at the edge of the processing strip, so that spec sentence is now backed by an endpoint instead of implied by the Ask response.
2. **X-Ray source summaries.** `build_projection` emits `sources[field_key] = [{title, doc_type, refs[], host?}]` built from the claim's evidence links (`p.1`, `sheet <name>`, `row n`, `chunk n`), deduplicated per link. Titles of parked documents, documents judged `internal`/`noise`/`privacy_blocked`, and titles carrying an internal-note marker are skipped, and no evidence text enters the payload. `test_passport_xray_names_the_source_document_without_its_evidence_text` pins the shape and scans the serialized payload for the passage it must not carry; `test_p4_passport.PUBLIC_KEYS` gained `sources` as an allow-list entry (not a relaxation of the allow-list). Spec text updated in `specs/api-specification.md` (payload + dashboard shape), `specs/claim-lifecycle.md` (source-summary shape and exclusions) and `specs/frontend-specification.md` (X-Ray reads the projection; the strip reads `provider_status` from the dashboard).
3. **Defects the browser pass found, fixed.** (a) `/change` rendered a changed value as `[object Object]` — the report's `old`/`new` are provenance dicts, so `formatValue` now renders `value · unit · evidence_scope · claim_id · status · document_version_id`. (b) The applicability chip ran straight into its question (`unresolveddoes the supplier…`). (c) The grounded answer quoted the passage from character 0, so a question about recycled content was answered with the document header ("AIForgeIQ SYNTHETIC FIXTURE - …"). `answer.best_segment` now quotes the segment with the most query-term overlap, splitting on line breaks, sentence ends and dash separators but **never on a colon** — `Recycled aluminium content: 20 % (supplier typical value)` stays one piece — and `test_ask_grounded_citations` now asserts the value itself is quoted (`35`), not just the subject word.
4. **Kept deliberately:** the changed-values table shows the full provenance dict per side. It is the audit view of a report that is supposed to be checkable, and trimming it to value-only would hide which claim and which document version each side came from.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **199 passed**; `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Browser pass (Chromium against a throwaway DB at `/tmp` seeded through the real API, servers on `127.0.0.1:3021`/`:8021` so the operator's own `:3000`/`:8000` processes were untouched): `/` shows the product card, processing strip, `llm: mock · judge: rule` and the Ask box answering `Net mass: 1.42 kg [evidence:11]` with a citation chip; `/change` renders the 4-iteration trace, the changed values, affected claim, applicability and recommendations; `/passport/<public_id>` renders verified values with disclosure chips and an X-Ray naming `product_spec_sheet · product_spec · p.1`. No console errors, no failed requests; the public page issued exactly one API call (`/api/passport/…`). Screenshots: `docs/screenshots/p6-workspace.png`, `p6-change.png`, `p6-passport-xray.png`.
**Date:** 2026-11-28. **Supersedes:** item 5 ("deliberate omissions") of D-033.

## D-035 — P6 review pass, and the real corpus's seven defects

**Date:** 2026-11-28. **Supersedes:** D-034 item 3(a)'s full-provenance rendering and item 4 (kept deliberately), runbook §11 items 1 and 3.

**Decision — simplification (D-033/D-034 code, no behaviour promised beyond the tests):**
1. **One quote helper, not four.** `answer.best_segment` + `_excerpt` + `best_supported_unit` + `deterministic_answer` became `_segments`, `_clip` and one `_best_quote(question, units)` that scans every segment of every retrieved unit once and returns `(evidence_id, text)`. The old shape picked the best *unit* and then the best *segment inside it*, so a strongly matching long passage could win over a nearby line that actually stated the value. Same colon rule, same 200-character cap.
2. **Locator refs match what the parsers emit.** `_locator_refs` had branches for `cell` and `chunk` locators that no parser produces, and appended `host <host>` into `refs` *and* returned it as its own key, so the passport X-Ray printed the host twice. It now reads `page` → `p.N`, `sheet`, `row`, `col` (the xlsx parser's real column key — `cell` never existed) and returns `host` only as a field. `irrelevant` left the relevance deny-list; no classifier emits it.
3. **Dashboard counts only.** `GET /api/dashboard.processing` lost `failed[]` and `parked[]`: nothing consumed them, `by_status` already counts both, and the per-version rows (with error and park reason) come from `GET /api/documents`, which the strip already polls. The spec's example was corrected to match.
4. **Passport X-Ray filler removed.** A field with no source summary printed "no source document is published for this value" on every such field; the calculated note stays, the filler does not.
5. **Processing-strip header.** `ingest_status` was printed as a column name and the `th` cells had no right padding, so the header read `VERSIONINGEST_STATUSSHA-256`. Now "Ingest status" with spacing.

**Decision — defects only the real corpus shows (fixed):**
1. **The agent called an unverified claim "verified".** `agent/graph._reason` hardcoded "the verified value … was approved against version N", which is false when the rival is still `extracted` — and it explained nothing when `apply_impact_report` correctly flipped nothing. It now states the superseded claim's actual status, id and version: `recycled_content: the superseded version 4 stated 30 in claim 22 (status verified); the revised version states 0`.
2. **A grounded answer quoted a spreadsheet label.** The DPP draft keeps label and value in separate one-cell evidence units (`Recycled content` | `0.3`); the value shares no words with the question, so retrieval returned the label and the answer read `Recycled content [evidence:58]`. `answer._row_contexts` now joins the matched cell's row, **from the matched cell onward** (the columns before it are the sheet's key, not the answer), and `test_ask_quotes_the_value_beside_a_spreadsheet_label` pins it. The quote stays verbatim and the citation stays the cell retrieval returned.
3. **`/change` printed row ids as version numbers.** The event list rendered `v{old_version_id} → v{new_version_id}`, i.e. `v4 → v9` for a document whose versions are 1 and 2. `GET /api/change-events` now carries `old_version_no` / `new_version_no` and the page reads them.
4. **The before/after cells carried row ids.** `claim_id` and `document_version_id` were rendered inline next to the value (`30 · unit: % · … · claim_id: 22 · document_version_id: 4`). `formatValue` hides those two keys — they exist for provenance lookups, and the affected-claims list and the trace already name the claim. **This supersedes D-034 item 4**, which had kept the whole dict: what D-034 was protecting (which claim and version each side came from) is still visible in the report above and below the table, and printing a *row id* as if it were a version read as a false claim.
5. **Published fields were also listed "under review".** `gap_disclosures` was built from every field with an active claim, so the buyer page said `main_materials: under review` directly under the published MAIN MATERIALS value (17 entries). Published fields are excluded now (14 on the real corpus). Runbook §11 item 3 is closed.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **200 passed** (1 new ask test; the version-number assertion added to `test_at007_v2_version_detection`); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Real-corpus browser pass (throwaway DB at `/tmp/aiforgeiq-real`, seven ingestible Avonbrook documents + the parked pool spreadsheet, servers on `127.0.0.1:3021`/`:8021`): 33 claims, five approvals, publish v1 at 20 %, `Fiche_technique_6061-T6_rev2026-05.pdf` paired as v2, `run_investigation` → `report_ready` in 4 iterations, `apply_impact_report` → `[22, 24]`; `/` renders `5 of 25 fields verified · 20 % · 2 open conflicts`, the parked pool sheet with its reason, and the Ask answer `Recycled content · 0.3 · Alumarel fiche technique · done · typical value [evidence:58]`; `/change` shows `v1 → v2`, the real 30 → 0 / 2.1 → 8.6 diffs, both affected claims with reasons, the two applicability questions and the flip ids; `/passport/p3-test-amb-230` (v2) publishes `0 %` / `8.6 kg CO2e/kg` with `supplier-lot value`, an X-Ray naming `DPP_Data_Draft_AMB-230_Paul · product_spec · sheet DPP fields · row 5 · col C` and `Fiche_technique_6061-T6_rev2025 · technical_datasheet · p.1`, and a 14-entry under-review list with no published field in it. No console errors, no failed requests. Screenshots: `docs/screenshots/p6-workspace-real-corpus.png`, `p6-change-real-corpus.png`, `p6-passport-xray-real-corpus.png`.

**Observation, not fixed (extraction, not P6):** the approved `main_materials` value arrives from the mock extractor already truncated mid-phrase (`Precision TIG-welded low-carbon Québec aluminium (6061-T6) for`), and the passport publishes it faithfully. A buyer reads a sentence that stops; the defect is in extraction's value capture, which is outside this phase's commits.

## D-036 — The QR travels with the printed buyer passport, and the runbook stops saying the page is missing

**Date:** 2026-11-28. **Supersedes:** the "QR visible in operator UI — buyer page is the QR target" reading of `specs/frontend-specification.md` (kept, extended); runbook §0 status line, §6 QR note and §10 "QR scans to a 404" row.

**Decision:**
1. **The buyer page renders the same QR.** A buyer prints or saves `/passport/{public_id}` and hands it on; the page now carries the QR (128 px, white plate so it survives print) plus the encoded URL from the projection's own `qr_target` and a `Download QR PNG` action. It is the same public endpoint the operator UI uses (`GET /api/passport/{public_id}/qr.png`) — no new route, no new data, and nothing internal is fetched (AT-015 still holds: the page's only JSON call is the projection).
2. **The code stays a function of the stable `public_id`,** so a page printed from v1 still resolves to v2. The printed copy is not a frozen snapshot and the page says so.
3. **The operator UI gains the QR the spec already required.** `specs/frontend-specification.md` promised "QR visible in operator UI (downloadable PNG)" and no route rendered it; `/` now shows it once `public_id` exists, with the buyer-passport link and a download action.
4. **One download helper, `frontend/lib/qr.ts`.** `<a download>` is ignored for a cross-origin URL (API `:8000`, UI `:3000`), so the PNG is fetched and saved from a blob, falling back to opening the image. Both pages share it instead of duplicating the logic.
5. **`PUBLIC_BASE_URL` is a page URL, not an API URL.** The runbook had told the operator to point it at `http://<LAN-IP>:8000/api` because `/passport/{id}` "does not exist yet" — it has existed since P6. §0, §6 and the §10 troubleshooting row now say `http://<LAN-IP>:3000`, note that a phone cannot resolve `localhost`, and record that the PNG is rendered on demand so a changed base URL re-issues the code.

**Rationale:** the QR is a public artifact of a public id; showing it on the page a buyer already holds adds no exposure and makes the hand-on use case work. The operator card closes a spec line that had no implementation.

## D-037 — The printed buyer passport was unreadable; print gets its own palette

**Date:** 2026-11-28. **Extends:** D-036 (the buyer-page QR).

**Found (real Avonbrook corpus, throwaway stack on `127.0.0.1:3022`/`:8022`, published v1 at 24 %, `public_id` `ECEa8K3dPszR6x9UXKQjkw`):** printing `/passport/{public_id}` to PDF dropped virtually every published value. Chrome prints without background graphics by default, so the dark theme's `text-slate-100` values sat near-white on white paper — page 1 read as blank except headings, page 2's `2.1 kg CO2e/kg` and `2.982 kg CO2e` were barely visible. The page's `print:bg-white print:text-black` only recoloured `<main>`; every explicit colour utility inside it survived.

**Decision:**
1. **Print styles live in `frontend/app/globals.css`, scoped to `.passport-print`** (the buyer page's `<main>`), so the operator screens are untouched: white background, `#0f172a` ink, `#cbd5e1` rules, `print-color-adjust: exact`.
2. **Semantics survive the palette:** `data-print="label"` keeps field and block labels a shade lighter than their values; `data-print="bar-track"` / `bar-fill` keep the completeness bar readable; `data-print="qr-plate"` keeps the QR quiet zone white.
3. **Paper drops what cannot be clicked:** the X-Ray toggle and the download button carry `data-print="interactive"`. The X-Ray section as a whole is hidden while closed (it was printing as an empty outlined box) and prints its explanation plus the under-review list when open. `break-inside: avoid` on sections keeps a block on one page.

**Phone check (390 × 1200 viewport, real corpus):** no horizontal overflow (`documentElement.scrollWidth === clientWidth === 390`), the QR renders 128 px inside the card (`left 45 → right 173` inside `24 → 366`), the encoded URL wraps inside its paragraph, and the served `qr.png` is pixel-identical to `qrcode.make("http://127.0.0.1:3022/passport/<public_id>")` (`pixels_match True`, 410 × 410).

**Evidence:** `docs/screenshots/p7-passport-qr-phone.png` (390 px, QR section), `docs/screenshots/p7-passport-print-page2.png` (page 2 of the printed PDF after the fix).

**Note for the next browser pass:** the right-panel screenshot tool returned blank white frames for this tab once the page was scrolled, while the same live page reported `elementFromPoint` and a complete QR image — the phone capture above was taken with headless Chrome rendering the page inside a 390 px iframe, and the PDF with `--print-to-pdf`. Headless `--window-size=390` alone is not a phone: Chrome lays out wider than the window and clips.

**Result (2026-11-28):** `cd frontend && npm run lint` → clean; `npm run build` → clean; `cd backend && uv run pytest ../tests/test_p6_frontend_integration.py ../tests/test_p4_qr.py ../tests/test_p4_passport.py -q` → 10 passed.

## D-038 — "Verified" has to be traceable on screen: claim detail in `/evidence`, source lines under every buyer value

**Date:** 2026-11-28. **Fulfils:** `specs/frontend-specification.md` `/evidence` ("claim detail: verbatim evidence passages … locator chips (page/sheet/row/cell + unit_hash)"), which had shipped only as the Reconciliation surface. **Changes:** that spec's buyer-passport source bullet.

**Decision:**
1. **`GET /api/claims/{id}/evidence` now names the source as well as the text.** Each unit carries `document_title`, `doc_type`, `document_id`, `document_version_id`, `version_no`, `char_start`/`char_end` alongside the existing `verbatim_text`, `text_en`, `locator`, `unit_hash`, `assessment`/`assessed_by`. The claim's own `field_key`/`value`/`status` are returned at the top level. Purely additive — the P3 contract test uses `issubset`.
2. **`/evidence` gains "Claims & cited passages".** A filterable claim list next to a detail panel: the claim's value and status, then each cited unit as a card with locator chips (`p.1`, `sheet … · row … · col …`, host/url), `evidence #id`, the unit hash (12 chars, full value on hover), the support assessment with `assessed_by`, the document and version, and the **verbatim passage with the matched part marked** (English `text_en` shown beneath when it exists). A claim with no unit says so plainly: nothing to trace, counted as uncited by the publish gate.
3. **The match is literal and honest.** The value is matched against the whitespace-collapsed passage: exact substring first, then the longest trailing-punctuation-trimmed prefix, then a numeric token. When only part of the value appears, the page marks that part and says so ("the part of the claim value this passage actually contains") instead of implying a full match; when nothing matches, it says the value is not verbatim in the passage and never paraphrases it. This is what makes the known `main_materials` truncation visible rather than invisible. A PDF page is one evidence unit (2,953 characters on `AMB_Series_Product_Overview` p.1), so a long unit is shown as a contiguous excerpt around the match — ellipses at the cut, never reworded — with a **Show the whole unit** control that opens the full text.
4. **The buyer passport shows each field's source line under the value, always.** The X-Ray toggle no longer gates provenance; it expands only the under-review list (`gap_disclosures`) and is retitled. The public payload still carries source *names and positions* only — no passage text, no internal endpoint call (AT-015 unchanged).

**Rationale:** a `verified` chip with no visible source reads as an assertion, and the operator had no screen at all where a number and the sentence stating it could be seen together. The split is the point: the operator sees the passage, the buyer sees the position.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests/test_p7_claim_trace.py -q` → new suite green (payload + frontend contract); `uv run pytest ../tests/test_at001_005_extraction.py ../tests/test_p6_frontend_integration.py ../tests/test_p4_qr.py ../tests/test_p4_passport.py -q` → green; `uv run ruff check .` → clean; `cd frontend && npm run lint && npm run build` → clean.

## D-039 — The buyer passport speaks one vocabulary, and print fits two pages

**Date:** 2026-11-28. **Extends:** D-037 (print palette). **Supersedes:** the two-vocabulary reading of `specs/frontend-specification.md` (status chips *and* a per-field disclosure class) and the print spacing D-037 left behind.

**Found:** the buyer page named the same thing twice. The chips beside values printed the payload's raw class (`verified | supplier-declared | estimated`), while the summary chips printed the payload's other strings (`supplier-typical value`, `supplier-lot value`, `estimated (calculated)`, `ISO 9001 — in progress`) in a different amber style. A reader had to learn two vocabularies to read one page, and nothing said the words meant the same thing.

**Decision:**
1. **One label per value, produced in one place.** `disclosureFor(class, scope)` in `frontend/app/passport/[public_id]/page.tsx` is the only source of a label: `Verified` (product-level verified claim), `Supplier-declared · typical` (`supplier_typical`), `Supplier-declared · lot` (`supplier_lot`), `Estimated` (calculated), `Under review` (known field, not published). The payload's `status_disclosures` are translated through `STATUS_DISCLOSURES`; no raw payload string reaches the page. `ISO 9001 — in progress` is a status note rather than a class of evidence, so it keeps its own grey label instead of being forced into a class.
2. **The summary is derived, not copied.** `disclosureSummary` walks the published fields, adds the classes actually present, then any status notice the fields cannot carry — so the `Disclosures` row and the field chips cannot disagree. `Verified` is not repeated there: it is the norm, and every field already carries it.
3. **The key prints.** `How to read the labels` is a real section, one line per label including `Under review`, not a tooltip or a toggle: a printed copy explains itself.
4. **Print fits two pages.** The first pass left the two-line footer alone on page 3; tightening the rhythm then produced an empty page 3. `@media print` now sets `min-height: 0` on `.passport-print` (overriding the screen `min-h-screen`), page padding `12px 20px 0`, 12 px between sections, section padding `12px 16px` and no footer padding. The passport prints on two A4 pages, footer included.

**Checks (real Avonbrook corpus, throwaway DB at `/tmp/aiforgeiq-passport`, backend `127.0.0.1:8031`, production frontend `127.0.0.1:3031`, published v1 `BrIH4BiA0d1Yi2gNdSHQdg` at 24 % with all three classes present — `supplier-typical` recycled 30, `supplier-lot` carbon 8.6, `estimated` 12.212):**
- **Phone (390 × 844):** `documentElement.scrollWidth === clientWidth === 390`, zero elements past the viewport edge, every chip on one line (widest `Supplier-declared · typical`, 167 px), the summary wraps to two rows, and the expanded under-review list (17 items) adds no overflow.
- **Print (headless Chrome `--print-to-pdf`, A4):** 2 pages. Page 1: header, completeness, `Disclosures`, the key, Identity. Page 2: Materials through the QR card and the footer. No blank trailing page, no clipped chip or value.

**Result (2026-11-28):** `cd frontend && npm run lint` → clean; `npm run build` → clean. The print and phone measurements above come from the production build, not `next dev`.

**Extends (same decision): claim status in plain words, and the key aligns on paper.**
5. **`/evidence` stopped saying "Verified" for a claim.** The claim list showed `VERIFIED` and `EXTRACTED` side by side, which reads as a ranking of one thing rather than two axes: a claim *status* (what happened to the claim) and a passport *label* (what the buyer is told). Statuses now display as `Machine-extracted`, `Needs review`, `Human-approved`, `Rejected` (`CLAIM_STATUS_LABELS` in `frontend/app/evidence/page.tsx`), each chip carries its meaning as a hover title (`CLAIM_STATUS_MEANINGS`), and a four-card key above the claim list spells out what each one means — including that a machine-extracted value is a candidate the pipeline read out of a passage, that it can be wrong (a truncated sentence, a misread row), and that it never appears on the passport.
6. **The printed key is a table, not a ragged list.** `How to read the labels` now lays out as `sm:grid-cols-[15rem_minmax(0,1fr)]`, so every meaning starts at the same x instead of beginning under whatever chip width that row happened to have; on a phone it stays one column, chip above meaning.

**Print/phone check for the unified labels (this run: production build `next start` on `127.0.0.1:3022` against the real Avonbrook corpus on `:8022`, published v1 `ECEa8K3dPszR6x9UXKQjkw` at 24 %):**
- **Print (`--print-to-pdf`, A4):** 2 pages, no blank trailing page. Page 1: header, completeness, `Disclosures`, the label key, Identity. Page 2: Materials, Origin, Sustainability, the QR card, the two-line footer. Every chip prints whole (`Supplier-declared · typical` fits on one line), no value or source line is clipped, and the key's meanings are left-aligned in one column.
- **Phone (390 px, headless render):** the five labels render at chip size without wrapping, `Supplier-declared · typical` fits its column, the key stays one column, and the source lines wrap under their values.

## D-040 — A value is published whole, and its scope comes from the row that states it

**Date:** 2026-11-28. **Fixes:** extraction. **Extended by:** D-039 (the buyer labels that made both defects visible).

**Found:** the unified buyer labels exposed two extraction defects on the real corpus. `main_materials` published as `Precision TIG-welded low-carbon Québec aluminium (6061-T6) for` — a sentence cut at the PDF's line wrap. And `recycled_content` 30 % / `carbon_footprint_per_kg` 2.1 kg CO2e/kg published behind `Verified` although the corpus states them as the supplier's *typical* figures.

**Decision:**
1. **A wrapped line is still the same value.** `_clean_text_value` now rejoins lines while the value has no finished sentence, no bullet, no known label and no stop label, deciding on the sentence rather than on line length — the old "both lines under 60 characters" heuristic failed on a 61-character first line. Joining stops at a bullet (`• Finish:`), a field label, a stop label or `_MAX_TEXT_VALUE`, so one value never swallows the next.
2. **Scope is read from the value *and* the row.** `_evidence_scope(raw, context=…, field_key=…)` takes the spreadsheet row's trailing cells (source, status, comment) as context: `typical`/`typique` ⇒ `supplier_typical`, `lot`/`batch` ⇒ `supplier_lot`. For the material-level hotspots (`recycled_content`, `carbon_footprint_per_kg`, `specs/claim-lifecycle.md` rule 3), a row whose source names a supplier datasheet (`fiche technique`, `technical datasheet`, `data sheet`) is `supplier_typical` as well — a draft that copies a datasheet's environmental figure carries a grade-level value, matching the LLM prompt's rule that a supplier datasheet's typical value is never `product_level`.
3. **`supplier_typical` is the correct scope, from the best evidence.** The fiche rev2025 states `Contenu recyclé / typique / 30 %` and `Empreinte carbone / typique / 2,1 kg CO2e/kg`; Paul's draft copies both (`Recycled content | 0.3 | source: Alumarel fiche technique | comment: typical value`, `Carbon footprint - aluminium | 2.1 | kg CO2e/kg | source: Alumarel fiche technique`). The per-lot table's `0 %` / `8,6` belongs to lot 26-0611 — a different batch, kept as its own `supplier_lot` claim and never substituted for the product. No product-level corroboration for 30 % / 2.1 exists, so `specs/claim-lifecycle.md` rule 1 applies: they publish as `supplier-declared` with the mandatory `supplier-typical value` disclosure, and the buyer chip reads `Supplier-declared · typical`.
4. **The buyer page needed no change.** `_disclosure_class` already maps a verified `supplier_typical`/`supplier_lot` claim to `supplier-declared`, and the D-039 label mapping already turns that plus its disclosure into the supplier words; the fix is entirely in what the claim's scope says.

**Checks (2026-11-28):**
- `uv run --project backend python scripts/verify_real_corpus.py` → **GATE: PASS**. The two new gates hold on the real corpus: the overview material claim is `Precision TIG-welded low-carbon Québec aluminium (6061-T6) for lightweight stiffness and corrosion resistance.` (whole sentence), and the draft DPP's `recycled_content` / `carbon_footprint_per_kg` are `supplier_typical` while its `main_materials` stays `product_level`. 31 claims, trace violations 0, still exactly one unresolved conflict (`net_mass_kg` 1.24 vs 1.42).
- `cd backend && uv run pytest ../tests -q` → **213 passed** (new `tests/test_p7_value_scope_integrity.py`, 9 tests: wrapped sentence kept whole, join stops at a bullet/a finished line/a label, the draft row comment and datasheet source both yield `supplier_typical`, an unsourced product row stays `product_level`, a BOM-sourced material stays `product_level`, and a verified `supplier_typical` claim projects as `supplier-declared` with its disclosure).
- `uv run ruff check .` → clean.

**Known limitation:** the scope fix changes extraction, not stored rows. A database ingested before this commit keeps the old tags until its documents are re-ingested (new claims, history preserved); nothing is mutated in place.

## D-041 — Under-review fields are filed under the passport's four cards

**Date:** 2026-11-28. **Extends:** D-038 (the under-review toggle) and the projection contract in `specs/api-specification.md`.

**Found:** the under-review list printed as one flat, alphabetical run of `field: under review` strings. After the values were grouped into Identity / Materials / Origin & manufacturing / Sustainability, the open items sat in a single list under all four cards, so an open sustainability field read next to identity fields and the reader had to know the field set to file it.

**Decision:** the grouping is computed where the field set lives. `build_projection` adds `blocks[block].under_review` — that block's fields from `BLOCKS` that are known to the corpus but not published — beside the existing `fields`/`verified`/`total`. The flat `gap_disclosures` list stays in the payload (older snapshots and any other consumer keep working), and the buyer page renders the grouped cards when the payload carries them, falling back to the flat list otherwise. Nothing new is exposed: the same field names, no values, no passages.

The card labels use the same humanised field names as the value rows, with acronyms kept: `hs_code` reads **HS code**, not "Hs code" (`ACRONYMS` in the page).

**Checks (2026-11-28):** `cd backend && uv run pytest ../tests/test_p4_passport.py ../tests/test_p7_buyer_source_line.py -q` → green, including `test_under_review_fields_are_filed_under_their_block` (the grouped fields partition `gap_disclosures` exactly, identity holds `product_identifier`, sustainability holds `carbon_footprint_per_kg`, materials empty), the frontend contract that the page groups by block and keeps the flat fallback, and `test_under_review_card_keeps_acronyms_capitalised`; `uv run pytest ../tests -q` → 216 passed; `uv run ruff check .` → clean; `cd frontend && npm run lint && npm run build` → clean. Screenshots on the re-ingested demo passport (`docs/screenshots/`): `p7-passport-under-review-by-block.png` (the four cards, `HS code` capitalised), `p7-passport-disclosures-phone.png`, `p7-passport-whole-material-phone.png`, `p7-passport-supplier-typical-phone.png`.

## D-042 — Jev removed: one retrieval architecture, one deterministic judge

**Decision:** The optional Jev/TypeSafe AI enhancement is removed from the product, not merely left disabled.
1. `JEV_PROFILE`, `JEV_API_URL`, `JEV_API_KEY` and the `TYPESAFE_API_KEY` non-variable are gone from `Settings`, `.env.example` and the docs; no Jev HTTP client, no `JevProvider`, no `JevReranker`.
2. `get_judge()` takes no settings and always returns `RuleGrader`; `provider_status` reports `{llm, judge}` with `judge = "rulegrader"`, and the dashboard's "requested Jev profile was a fallback" warning is deleted (there is nothing to fall back from).
3. `agent_runs.jev_profile` is dropped from the model and the change-event payload; the frontend shows only `llm_profile`.
4. `tests/test_no_jev_init_when_disabled.py` becomes `tests/test_no_provider_client_when_disabled.py`: same no-network guarantee (HTTP clients and sockets patched to raise while `LLM_PROFILE=off`), without the Jev-specific environment setup.
5. The specs and runbook now describe Standard RAG as the only retrieval architecture; D-003/D-010's optional enhancement mode and D-004's Jev rung are superseded in that respect.

**Rationale:** A configuration switch that can never activate its own mode is dead weight and a source of false claims about the system's capabilities. Removal matches the owner's decision (2026-11-28) and simplifies both the deployment story and the demo: retrieval is BM25+vector+RRF+StandardReranker, support assessment is RuleGrader, and nothing in either path can open a network connection.

**Note:** existing local SQLite files keep the nullable `agent_runs.jev_profile` column (SQLite has no drop-in migration here; `create_all` simply stops writing it). Fresh databases do not create it. `assessed_by` historically may contain `"jev"` in old rows; new rows only ever record `rulegrader|llm|operator`.

**Result (2026-11-28):** `cd backend && uv run pytest` → **213 passed**; `uv run ruff check .` clean.
**Date:** 2026-11-28. **Supersedes:** the optional-enhancement half of D-003/D-010, the Jev rung of D-004, and the Jev clauses of D-013.

## D-043 — Keep document version numbers out of the workspace summary table

**Date:** 2026-11-28.

**Decision:** The Knowledge Workspace processing table omits the `v1`/`v2` column. It is a summary of document processing state, where the per-version ingest status already communicates what needs attention. Version numbers and lineage remain stored and visible in evidence provenance, document detail, and change-impact views, where they explain which source or revision is involved. This changes presentation only; version detection, immutable version rows, and change events are unchanged.

**Rationale:** A first-upload label such as `v1` does not add useful context in the initial processing summary and can read like a product release number. Operators can inspect version lineage where it matters for tracing or comparing revisions.

## D-044 — The change-impact beat is reachable from the operator surface

**Date:** 2026-11-29. **Fixes:** the P5 integration gap recorded in `docs/demo-runbook.md` §11.2 and the unactionable `pending_confirmation` state on `/change`. **Extends:** D-018 (agent boundary), `specs/autonomous-change-impact-agent.md`, `specs/api-specification.md`.

**Found:** `run_investigation` (`backend/app/agent/graph.py:213`) and `apply_impact_report` (`backend/app/change_impact.py:50`) had **no call sites outside `tests/`** — `change_events.py` said so in its own docstring ("These routes only read"). In the running app the chain stopped at `pending_confirmation`: `investigating` and `report_ready` were unreachable, the deterministic flip never ran, and an event could never resolve. The screen told the operator the investigation "starts once the operator confirms the version pairing", but the pairing is written atomically at upload (`documents.py:134-170`), so there was nothing left to confirm and no control to press. `specs/api-specification.md` listed no endpoint for either step while calling its table "V0-complete", so the code could satisfy the API spec and still violate the lifecycle spec — a spec defect, not only a code gap.

**Decision:**

1. **Two endpoints, two steps, both human-triggered.** `POST /api/change-events/{id}/investigate` runs the bounded agent and persists `agent_runs` + `impact_report` (`pending_confirmation` → `report_ready`; `409` otherwise). `POST /api/change-events/{id}/apply` is the deterministic service. They are deliberately separate calls: one request that let agent output mutate claim state would erase the boundary `test_p5_agent_tools.py` guards and AT-016 asserts.
2. **No separate "confirm pairing" endpoint.** The pairing is confirmed by `POST /api/documents/upload` (`same_logical_document_id` + `confirm_as_new_version=true`); a confirm route would have nothing to change. `/change` therefore offers *Run investigation* and its trace copy now says the pairing was already confirmed, instead of implying a confirmation step that does not exist. The `pending_confirmation` status keeps its spec name.
3. **A failed run must not strand the event.** Any exception from the agent resets the status to `pending_confirmation` (after a rollback) before the error is returned, so the operator can retry; the `agent_runs` row keeps the failure and the trace.
4. **`/change` stays its own screen; it is not merged into `/evidence`.** They answer different questions — *what did the revision do?* versus *is this value true for my product?* — and an agent trace must never sit beside approval buttons: that is the actor confusion D-039 and the determinism boundary exist to prevent. `/evidence` already carries the re-decision path, and `/change` links straight to it once claims are flipped. The missing piece was transport, not page structure; merging would also bury a four-iteration trace inside a five-panel page.
5. **Docs brought back in line:** both endpoints added to `specs/api-specification.md`; `docs/demo-runbook.md` §7.2 now uses `curl` instead of a Python heredoc, and §11.2 is closed (remaining gaps renumbered).

**Checks (2026-11-29):** `cd backend && uv run pytest -q` → **219 passed** (6 new in `tests/test_p5_change_event_api.py`: run/persist, trace+report served to the screen, second run `409`, unknown event `404`, apply flips and is idempotent, apply before a report `409`); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Not checked: the two buttons were not clicked in a browser (no servers started); the endpoint behaviour they call is covered by the new tests.

**Known limitation:** the agent is deterministic, not LangGraph-driven (`specs/architecture.md` still names LangGraph; `backend/app/agent/graph.py` is a fixed versions → claims → evidence → report sequence). Outcomes and bounds match the spec; "the agent decides what to investigate next" overstates V0 and is left as-is for V1.

## D-045 — A claim names the revision that moved it, and the agent decides what to read

**Date:** 2026-11-29. **Fixed by D-044's closure:** the change-impact loop reached `/evidence`, but without context. **Extends:** `specs/autonomous-change-impact-agent.md`, `specs/architecture.md`, `specs/api-specification.md`.

**Found:** (a) after a flip, `/evidence` showed a bare `Needs review` chip — the reviewer had no way to tell a change-impact flip from a conflict or weak evidence, and no way back to the revision. `claim_status_history` recorded the flip (`{code: "change_event_impact", change_event_id}`) but **no route read that table**. (b) `specs/autonomous-change-impact-agent.md` says the agent is "autonomous in deciding what to investigate next", while `graph.py` ran a hard-coded versions → claims → evidence sequence — so the spec sentence described something the code did not do.

**Decision:**
1. **The claim carries its own cause.** `GET /api/products/{id}/claims` returns `flagged_by_change_event` (`{change_event_id, from_status, to_status, at}`) derived from the claim's **latest** `claim_status_history` row — present only while that latest transition is the deterministic flip. An operator decision ends it, so the badge cannot outlive the flag. The first implementation read the newest *flip* rather than the newest *transition* and kept the badge after re-approval; the test `test_the_flag_clears_once_the_operator_redecides` caught it.
2. **Both directions are linkable.** `/evidence` badges the claim (`flagged by change event #N` → `/change?event=N`) and marks it in the list; `/change` renders each affected claim id as a chip to `/evidence?claim=N`. Both pages read that query parameter into their selection state.
3. **The plan is agentic; the writes are not.** New `backend/app/agent/planner.py`: a `Planner` interface with two implementations. `RulePlanner` is the reproducible policy (versions → claims → evidence) and runs under `LLM_PROFILE=mock|off`, which keeps the demo and every test offline and deterministic (R15). `ModelPlanner` asks a chat model which read-only tool to call next, sees counts and ids only, and validates the answer against `READ_TOOLS`; a redirected document id, an out-of-set tool, or a transport/schema failure falls back to the rule policy instead of aborting. **`generate_impact_report` is not a planner choice** — the loop always performs the report write as its final iteration, so no plan can put a write mid-run. A step that raises is recorded in the trace as `{"error": …}` and the investigation continues (bounded by the same budget).
4. **The line I did not cross.** "Agentic" applies to *what to investigate*, not to *what changes*. The deterministic flip (`change_impact.apply_impact_report`), approvals, publication and the publish gate stay in plain Python outside the agent package, per AGENTS.md policy 7 and the `claim-lifecycle.md` ownership rule. Making the agent apply its own report would violate AT-016/AT-031, so it was not done even though the request could be read that way; the investigation is now model-planned, the state transitions are not.
5. **Specs corrected rather than left aspirational:** `architecture.md` no longer claims LangGraph (it says LangGraph-shaped, LangGraph not a V0 dependency), the agent spec gains "Who chooses the next tool", and the claims-list row documents `flagged_by_change_event`.
6. **The split carries no Jev field.** `agent_runs` records only `llm_profile`. This branch was cut from `main`, which still had `jev_profile`, so dropping the column here rather than at merge time kept the two diffs identical and a database created by either side working against the other. The merge with `main` completed the removal (D-042): `agent_runs.jev_profile`, the `JEV_*` settings and the Jev client no longer exist anywhere in the tree.

**Checks (2026-11-29):** `cd backend && uv run pytest -q` → **230 passed** (6 endpoint tests, 6 planner tests, plus the two claim-provenance tests); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → clean. Also checked by hand in a browser against a throwaway database: **Publish passport** published version 1, **Run investigation** reached `report_ready` in 4 planner-chosen iterations, **Apply impact report** moved claim #1 to `needs_review`, the `/evidence` badge read `flagged by change event #1` and navigated to `/change?event=1`, and the gate then re-closed (Sustainability `WOULD BLOCK PUBLISH`, button disabled).

**Known limitations:** the model planner is unexercised by the suite (tests cover its validation and fallback with fakes, never a live provider), and the report is still **assembled** deterministically from what was read rather than authored by the model — the model chooses reads, the schema-validated builder writes the recommendation. LangGraph remains a V1 wiring detail.

## D-046 — The publish button lives on the gate it answers to

**Date:** 2026-11-29. **Closes:** `docs/demo-runbook.md` §11 item 1 ("no page has a publish button"). **Extends:** `specs/frontend-specification.md` §`/evidence` (Publish readiness).

**Found:** `POST /api/products/{id}/passport/publish` worked and was covered by AT-013, but nothing in `frontend/` called it — `lib/api.ts` had no publish method at all. `/` showed `would publish` and `/evidence` showed per-block readiness, so the operator story ended one click before its point: the human approval that turns verified claims into an immutable snapshot could only be performed with `curl`.

**Decision:**
1. **One button, on the readiness section.** *Publish passport* sits in the `Publish readiness` header on `/evidence` — the same deterministic `publish_gate_report` the button's disabled state reads, so the control and its refusal can never disagree. Pressing it posts the existing endpoint with `actor: "operator"`; the server re-runs the gate and writes the snapshot.
2. **Disabled, not hidden.** A refused gate leaves the button visible but disabled, with a tooltip pointing at the block cards that say why. The gate is server-owned (AT-013); the UI only reflects it, and it re-reads the product after every action.
3. **The result is stated, not implied.** A success banner reports the new `version_no` and links to `/passport/{public_id}`, because the stable `public_id` is the point of re-publishing.
4. **No extra confirmation dialog.** The action is additive and append-only (a new immutable row; earlier versions are untouched), so a mis-click costs a version number, not data. Adding a modal would be UI the spec does not ask for.
5. **Runbook corrected:** the status paragraph, §5.3 and §11 item 1 no longer claim publication is curl-only. The remaining screen gaps are now named there instead: document upload and manual claim entry.

**Checks (2026-11-29):** `cd frontend && npm run lint` → clean; `npm run build` → clean (7 routes, `/evidence` 8.57 kB). The endpoint the button calls is covered by the existing publish suite (`test_p4_*` / AT-013: gate refusal, v1 snapshot, re-publish v2 behind the same `public_id`). Backend unchanged, so `uv run pytest -q` stays at **227 passed**. Not checked: the button was not clicked in a browser.

**Known limitation:** there is still no screen control for upload or manual claim entry, so the browser-only workflow gate in `specs/testing-and-acceptance.md` (P6) is not yet met end to end; that is the next slice, not part of this one.

## D-047 — The research contract matches the code, pin for pin

**Date:** 2026-11-29. **Fixes:** three deviations found by reviewing the research layer against `specs/web-research.md` and `specs/api-specification.md`. No change to the evidence or approval boundary.

**Found:** (a) D-028's "a pin outside the selectable set is `400` before any call is made" did not hold under `WEB_RESEARCH_PROFILE=off`: the guard was `if allowed and …`, so an empty set skipped validation, and `POST /api/research {"provider": "not-a-backend"}` answered `200 provider_off` while writing `requested_provider: "not-a-backend"` to the audit row — a backend that cannot exist. (b) The API spec promises `failures`, `skipped`, `created_documents` and `reused_documents` on every result, but `provider_off` and `no_results` omitted all four (`provider_error` omitted two), leaving the UI's guards as the only thing between the contract and an `undefined`. (c) `GET /api/research` reported `settings.web_research_profile`, so a `webrouter` deployment whose package is missing said `webrouter` while every run row truthfully said `off`.

**Decision:**
1. **`auto` is not a pin.** It is WebRouter's own order and the only route to the keyless tiers, so it stays valid everywhere; any *named* provider must be in the selectable set, including when that set is empty. Under `off` the refusal says so — "web research is off (WEB_RESEARCH_PROFILE=off), so no backend can be pinned" — instead of offering an empty list to choose from.
2. **One envelope.** `WebResearchService._payload` emits `failures`, `skipped`, `created_documents` and `reused_documents` always; the success path overrides them with what the run produced, so a degraded result says "nothing fetched, nothing created" explicitly rather than by omission.
3. **The listing reports what is running.** `profile` comes from the resolved provider (`request.app.state.web_research.provider.name`), matching `research_runs.profile`; the default `provider` still reports the configured pin, which is what a run will genuinely ask for.

**Checks (2026-11-29):** `cd backend && uv run pytest ../tests/test_web_research.py -q` → **29 passed** (three new: `test_off_profile_rejects_a_named_pin_before_any_call`, `test_degraded_run_keeps_the_documented_envelope`, `test_listing_reports_the_active_profile_when_webrouter_degrades`); `uv run pytest -q` → **233 passed**; `uv run ruff check .` → clean. Earlier live probe of the same request returned `200` with `requested_provider: "not-a-backend"`; after the fix it returns `400`, and a provider-less run still returns `provider_off` with the full envelope.

**Left alone (recorded, not contract-breaking):** `web-research.md` says `mime_type = text/markdown` while the code writes `text/<content_format>`; `docs/demo-runbook.md` has no research act; the source card shows evidence ids only inside the passage picker.

## D-048 — Change events cover two different documents, not only a revised one

**Date:** 2026-11-29. **Extends:** D-018/D-019 (the change-event contract), D-026/R17 (reconciliation), `specs/document-ingestion.md` (version pairing). **Spec/docs only — no code or tests in this change.**

**Found:** every `change_events` row was created by the upload version-pairing path (`same_logical_document_id` + `confirm_as_new_version=true`), and the agent's pair was always `old_version_id`/`new_version_id` of one `document_id`. So the corpus's most consequential disagreement could never reach the change path: `AMB_Series_Product_Overview.pdf` (published 2026-03-01, "100% North American supply chain", Québec aluminium) and mill certificate `CU-26-0611` (issued 2026-05-24, billet cast in the UAE, lot 26-0611 at 0 % recycled) are **different documents**. Reconciliation classified such pairs (`superseding` when `_is_newer`, else `contradiction`) but stopped at a claim-level assessment: nothing investigated what the newer document does to an already **verified** claim, nothing persisted which document was newer, and the change screen had no way to show the pair. The gap was in the specification, not only the code.

**Decision:**
1. **Two kinds, one contract.** `change_events.kind ∈ revision | cross_document`. `revision` is unchanged: two versions of one document, human-confirmed at upload, `recency = null`. `cross_document` compares versions of two **different** `document_id`s that state different values for one product + `field_key`. Both use the same read-only agent, the same report schema and the same deterministic flip; only the pair and the event's origin differ. `pending_confirmation` keeps its name and means *recorded, investigation not run*; for `revision` it also records the human pairing.
2. **Recency is deterministic and persisted, never the agent's.** Ladder: `doc_creation_date` → `doc_received_date` → `uploaded_at`, then document-type reliability (the rank `reconciliation.py` already uses), else **no ordering** (`basis="none"`, `newer_version_id=null`). Arrival order never decides: an older document ingested late still loses to a newer one already present. `change_events.recency` stores `{basis, newer_version_id, older_version_id}`; the report's `source_pair.recency_basis` must match it and its `changed_values` must cite evidence from **both** documents, or `generate_impact_report` rejects the report.
3. **A newer document proposes; it does not approve.** The flip targets the older **verified** claim only (existing `apply_impact_report`), the newer document's claim stays `needs_review`, and no document, version, claim or evidence row is merged, rewritten or deleted. With `basis="none"` the report must carry `unresolved_questions` and must not recommend replacing one value with the other.
4. **Bounded automatic opening.** The ingestion validation pass opens a cross-document event only when the disagreement affects a **verified** claim (the value publication depends on). Everything else stays in the reconciliation panel, where a human can open an event deliberately via `POST /api/change-events {product_id, field_key, claim_ids:[a,b]}` (agent/llm actor → 403; same-document claims → 400, because that is the upload pairing path). This keeps agent spend proportional to real publication risk instead of opening an event per competing claim.
5. **`supplier_lot` rows are still not competitors.** A lot cert and a typical-value datasheet disagree about applicability, not about which batch is real, so they never open a cross-document event against each other; the flip targets whatever claim stands in the product-level slot.

**Rationale:** the user's point is the honest reading of the corpus — the failure customers actually hit is "two documents disagree, one is more recent", not "someone edited a file". Reusing the existing investigation/flip machinery keeps one ownership boundary (agent reports, deterministic code flips, human decides) instead of adding a second change mechanism, and reusing the existing date/reliability helpers keeps reconciliation and change impact from disagreeing about which document is newer. The alternative — treating the overview/cert pair as a revision — would have falsified provenance, and treating it only as a claim conflict hid the newest evidence's effect on a published value.

**Spec/docs updated:** `specs/autonomous-change-impact-agent.md` (trigger kinds, deterministic recency, tool notes, report schema + validation, cross-document walkthrough), `specs/requirements.md` (R22, AT-033/AT-034), `specs/database-schema.md` (`change_events.kind`/`recency`, `reconciliation_assessments.change_event_id`, invariant 8), `specs/claim-lifecycle.md`, `specs/api-specification.md` (`POST /api/change-events`, `kind`/`recency` on reads), `specs/architecture.md`, `specs/document-ingestion.md`, `specs/frontend-specification.md` (`/change` rows), `specs/overview.md` (second change shape beat), `specs/testing-and-acceptance.md` (AT-033/034 explicitly not yet implemented), `docs/origin-and-tariff-evidence.md`, `docs/demo-runbook.md` §7.

**Status:** specification and documentation only. No model column, route, recency helper, agent change or test was added; `uv run pytest` is unchanged by this entry. AT-033/AT-034 are named in `specs/requirements.md` as the red tests to write next, before the implementation. **Supersedes:** the implicit assumption in D-018/D-019 and `specs/document-ingestion.md` that a change event always compares two versions of one document.

**D-048 addendum (2026-11-29) — how the newer value is adopted.** Three points the first entry left implicit, now part of the contract:
1. **Adoption is a claim decision.** Going with the newer document means `approve` on the newer document's **own** claim (its evidence is already attached) plus `reject` of the superseded claim with a reason, or one `POST /api/claim-conflicts/{id}/resolve`. `override` is explicitly **not** this path: `review.override_claim` edits the value in place and does not change `source_document_version_id`, so the newer number would publish under the older document's provenance — the exact failure the product exists to prevent. Override stays for a value the operator types against a claim whose source is already correct (D-026).
2. **The event closes only when every affected claim is decided.** `reconcile_change_events` resolves on `all(claim.status in {verified, rejected})` over `affected_claim_ids`; approving the newer claim alone leaves the event `report_ready`. The projection takes a field's most recently verified claim (`review._verified_by_field`), so deciding one side without rejecting the other leaves the published value resting on row order rather than on an explicit decision.
3. **`recency.basis="none"` has no flip target and closes through its own route.** The report carries no `flip_to_needs_review` action, `apply_impact_report` returns `[]`, no value is preferred, and the event is closed by `POST /api/change-events/{id}/resolve` with a required reason, recording `change_events.resolution = {outcome:"contradiction_acknowledged", basis:"none", reason, actor}`. The first draft of this addendum said conflict resolution closed it; that was **unreachable**, because a `claim_conflicts` row exists only for comparable scalar claims and may never be created (multi-valued fields, a hand-opened event, a pair the classifier skipped), so closure cannot depend on one. Conflict resolution stays a separate review action that neither opens nor closes a change event. "No ordering" therefore stays a genuine contradiction instead of an implicit supersession.

**Docs updated:** `specs/claim-lifecycle.md` (adoption paragraph, override/accept bullets, field-resolution note, `basis="none"` closure), `specs/autonomous-change-impact-agent.md` (proposes/approves paragraph, lifecycle step 4, cross-document walkthrough), `specs/requirements.md` (R22 + AT-033/AT-034 now assert the adoption path and both end states), `specs/testing-and-acceptance.md`, `specs/api-specification.md` (`POST /api/claim-conflicts/{id}/resolve` row; override and apply notes), `specs/frontend-specification.md` (`/change` post-report actions), `specs/database-schema.md` (`change_events.resolution`), `docs/demo-runbook.md` §7.4. **Implemented (2026-11-29).** `change_events.kind`/`recency`/`resolution` (+ an additive column migration for existing local databases), `backend/app/change_detection.py` (`compute_recency`, `open_cross_document_event`, `auto_open_cross_document_events`), `POST /api/change-events`, `POST /api/change-events/{id}/resolve`, cross-document fields in the report schema with validation (`kind`, `source_pair`, distinct-basis check, both-documents evidence, no flip under `none`), the event payload's `kind`/`recency`/`resolution`/`source_documents`, and the `/change` kind chip, recency sentence and acknowledgement control. Opening is bounded: ingestion opens one event per **`(field_key, version pair)`** only where a **verified** claim is affected, so two fields in disagreement are two events and re-processing one document opens neither again; the event persists `field_key` for that identity. `POST /api/change-events/{id}/resolve` refuses (409) anything that is not a `cross_document` event with `recency.basis="none"` — a revision or an ordered pair is resolved by deciding its claims. `upload_date` compares calendar days, so `basis="none"` is genuinely reachable (two undated, same-type documents ingested the same day); `reconciliation._is_newer` now compares the same way, so the classifier and the change layer cannot disagree about which document is newer. Tests: `tests/test_p5_cross_document.py` (AT-033, AT-034, automatic opening) — `uv run pytest` 236 passed, `uv run ruff check .` clean, `npm run lint` + `npm run build` clean.

## D-049 — Extraction links each claim to the passage that states it; it does not retrieve

**Date:** 2026-11-29. **Fixes:** a spec/code divergence found while answering "does the AI infer claims from RAG?" — `specs/architecture.md` and `specs/rag-pipeline.md` described the ingestion graph as retrieving via Standard RAG before grading. **Spec/docs only — no code or tests in this change.**

**Found:** `specs/architecture.md` wrote the ingestion graph as `extract claims → retrieve via Standard RAG → link evidence + support assessment`, and its data-flow sketch repeated "Standard RAG retrieve" between extract and link. `specs/rag-pipeline.md` listed "the extraction graph" among the pipeline's consumers and said extraction-graph candidates "retrieve supporting/conflicting units via Standard RAG (steps 1–10)". The code does neither. `ingestion/pipeline.py` hands `llm.extract_claims` the evidence units of the version being ingested; `ingestion/linking.create_claims` grades each candidate with `RuleGrader` against the unit its `evidence_unit_id` names (an id `providers/llm.py::_candidates` drops unless it was supplied); the only importers of `retrieval/pipeline.py` are `api/routes/search.py`, `answer.py` and `agent/tools.py`. Disagreement between claims is handled by `ingestion/linking.detect_conflicts` and `reconciliation.assess_new_claim`, and corpus-wide reading is the Change Impact Agent's.

**Decision — fix the spec, not the code.**
1. **Retrieval cannot supply support for a claim.** A value is supported by the passage that states it. A corpus-wide hit from another document (a supplier datasheet's typical 30 % against a draft DPP row) is precisely the false product-level support the applicability rules exist to block (`specs/claim-lifecycle.md`, D-040). Grading a candidate against a *retrieved* unit would invert the provenance rule.
2. **It would be premature as well as wrong.** A version is indexed only after `ingest_status` leaves `linking` (the caller flips it to `complete` after indexing, so no poller sees an unsearchable but evidence-complete version). Retrieval at extraction time would query an index that does not yet contain the document being extracted, so the citing passage would often be missing from its own support set.
3. **The work the spec attributed to retrieval already exists, deterministically.** `detect_conflicts` (competing scalar values, `supplier_lot`/multi-value excluded), `reconciliation.assess_new_claim` (`new|correction|typo|duplicate|superseding|contradiction|insufficient`) and the change path (D-048) cover cross-claim and cross-document comparison without a query, an index dependency or a second ordering authority.
4. **If corpus context around a claim is ever wanted, the home is the agent's read-only tools or a review aid — never extraction.** Recorded here so the spec is not widened back by accident: extraction proposes from the document, deterministic code compares, the agent investigates, the human decides.

**Spec/docs updated:** `specs/rag-pipeline.md` (consumer list, endpoint bullet, "Integration points" section rewritten with the no-retrieval rule and the indexing-order reason), `specs/architecture.md` (ingestion graph description and data-flow sketch), `docs/decisions-log.md` (this entry).

**Checks (2026-11-29):** `cd backend && uv run pytest ../tests/test_p3_extraction_pipeline.py ../tests/test_p3_rulegrader_judge.py -q` → **9 passed** (exit 0), i.e. the behaviour the corrected wording now describes is the behaviour the suite exercises. No source file changed, so the full suite and `ruff` are unaffected and were not rerun.

**Status:** documentation only. The retrieval pipeline, the judge, the ingestion graph and their tests are untouched.

**Tests added (2026-11-29).** The boundary is guarded, not only documented. `tests/test_p3_extraction_pipeline.py::test_ingestion_never_queries_a_retrieval_index` patches `retrieval.pipeline.search`, `BM25Index.search` and `VectorIndex.search` to raise, then runs upload → process on the supplier declaration and still requires claims — a retrieval call anywhere in ingestion fails the test. `::test_each_candidate_is_graded_against_the_unit_it_cites` records every `RuleGrader.assess_support` call and requires one grade per claim, the pair `(field_key, cited evidence text)` to be present for every claim, and every graded passage to belong to the version being ingested. Verified to bite: planting a `retrieval.pipeline.search(...)` probe in `ingest_version` makes the first test fail (the worker dies, so no claims); restoring the file returns it to green. `cd backend && uv run pytest ../tests/test_p3_extraction_pipeline.py -q` → **7 passed**.

## D-050 — The review surface reads open conflicts and its field vocabulary from the server

**Date:** 2026-11-29. **Fixes:** the `/evidence` page had no conflicts panel, no gaps panel and no manual-claim entry, and `/` had no upload panel, although `specs/frontend-specification.md` requires all four. The backend actions existed (`POST /api/claims`, `POST /api/claim-conflicts/{id}/resolve`, `POST /api/documents/upload`); the UI never called them, and no read route exposed open conflicts.

**Decision:**
1. **`GET /api/claim-conflicts?product_id=`** returns open conflict groups (`resolved_at IS NULL`) as `{id, product_id, field_key, claim_ids, detected_at}`. Rows are still opened only by deterministic ingestion validation; the route is read-only, and resolving one stays the human `POST /api/claim-conflicts/{id}/resolve`.
2. **`GET /api/products/{id}` now also returns `fields` (sorted DPP field keys) and `scopes` (the applicability tags).** Both come from the same constants manual entry validates against (`FIELD_BLOCKS`, `SCOPES`), so a picker cannot offer a value the server will reject. This is additive; existing keys are unchanged.
3. **The UI now renders the missing controls:** an upload panel on `/` (file input + drop, the three server answers `already_ingested | needs_confirmation | stored`, and a confirmation that re-posts with `same_logical_document_id` + `confirm_as_new_version`), a per-version drawer on `/` (page count, mime, storage key, claims citing that version, each linking to `/evidence?claim=`), a conflicts panel on `/evidence` (choose the winning claim, reject the rest with a required reason), a gaps panel (a gap stays `[TBD]`, with a hand-off to manual entry), and manual claim entry (field, value-or-gap, scope, optional evidence-unit id; lands as `needs_review`).

**Rationale:** the storyline in the spec cannot be walked without these four steps, and the degraded path (`LLM_PROFILE=off` → manual entry → approve → publish) was unreachable from the product. Serving the vocabulary from the server, rather than duplicating the field list in the frontend, keeps the picker and the 422 validation from drifting. A dedicated read route for conflicts was preferred to deriving conflicts in the page: the page cannot know the `claim_conflicts` id that resolution requires.

**Docs updated:** `specs/api-specification.md` (new `GET /api/claim-conflicts` row; `fields`/`scopes` on the product summary). `specs/frontend-specification.md` already specifies these controls, so it needed no change.

**Checks (2026-11-29):** `cd backend && uv run pytest -q` → **241 passed** (exit 0), including the new `tests/test_review_surface_api.py` (vocabulary, manual entry over the served fields, and open-conflict listing → resolve → empty listing against a conflict produced by real ingestion); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → compiled, 7/7 pages. The UI was not clicked through in a browser.

## D-051 — Manual claims cite the product's own evidence: ingested documents or web research

**Date:** 2026-11-29. **Fixes:** manual claim entry accepted only a typed evidence-unit id, so the operator had no way to find the passage to cite; and the rule that a manual claim may cite either an ingested document or a web-research source was implicit.

**Logic (the note this entry exists for):**
1. **One evidence store, two sources.** Web research is ingested as a document with `doc_type="web_research"` and its pages become immutable evidence units exactly like PDF/XLSX pages. A manual claim therefore cites an `evidence.id` from either source, and provenance (document version, locator, hash, verbatim text) is identical.
2. **The picker reads stored evidence, not the retrieval index.** `GET /api/evidence?product_id=&q=&limit=` joins `evidence → document_versions → documents`, scopes to the product, and filters `evidence.text` when `q` is given. It does not call Standard RAG: the question is "which passage did I read?", not "which passages rank for a query", and it must work for a version whose ingest has not yet flipped to `complete` (indexed only after `linking`). The snippet is centred on the match so a page-sized unit shows why it matched.
3. **Scope is the product's corpus.** Documents are selected by `documents.product_id`; another product's evidence never appears, so a claim cannot borrow a different product's passage. A document uploaded without a product link is not offered (and remains reachable by typed id, which `manual_entry` already accepts).
4. **External support is labelled, not excluded.** `external_research` is true for `web_research`; the form marks it and restates that a block cannot publish on external research alone. The picker never auto-selects a unit: no link means an uncited operator assertion, which the publish gate counts as uncited rather than as internal support.
5. **The id field stays.** The picker fills the same evidence-unit id the API takes; a reviewer arriving from `/change` or `/evidence` can still type the id directly.

**Docs/API:** `specs/api-specification.md` (`GET /api/evidence`), `specs/frontend-specification.md` (manual-entry bullet). Tests: `tests/test_evidence_picker_api.py` — product scoping (two products, distinct bytes), text filter with a match-centred snippet, the external flag, and a manual claim citing a picked unit.

**Checks (2026-11-29):** `cd backend && uv run pytest -q` → **245 passed** (exit 0); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → 7/7 pages. The picker was not clicked through in a browser.

## D-052 — The claim and its evidence each have a human accept/reject step

**Date:** 2026-11-29. **Verified, then completed:** the claim loop existed server-side (`approve` → `verified`, `reject` with a required reason → `rejected`, history + audit row, rejected claims never re-approved), but the UI only exposed those actions inside reconciliation cards. A claim with no reconciliation assessment — the first claim for a field, a manual claim, a research claim — had no accept/reject control anywhere, even though its passages were shown. And `specs/rag-pipeline.md` promised "operator decisions write `claim_evidence.assessment` overrides" while no endpoint wrote that column.

**Decision:**
1. **Claim decision lives with the claim.** `ClaimDetail` now carries Approve and Reject (reason required, disabled without it). Approve flips the claim to `verified`; Reject flips it to `rejected`, is final for that claim (a replacement is a new claim, `409` otherwise), and keeps both in `claim_status_history` and `approval_records`.
2. **Evidence is judged separately, per link.** `POST /api/claims/{id}/evidence/{evidence_id}/assessment` sets `claim_evidence.assessment` to `supports | contradicts | insufficient` with `assessed_by` = the operator and `assessment_meta.previous_assessment` preserved. A non-supporting verdict requires a reason and returns a **verified** claim to `needs_review` (history code `evidence_assessment_override`), so a published value cannot keep resting on support a person has withdrawn. Confirming `supports` never verifies the claim by itself — only the claim decision does.
3. **Agent actors are refused** on both paths (`ensure_human_actor`), matching AT-016.
4. **The UI shows the material before the decision:** value, status, scope, origin, and for every unit the document, version, locator chips, hash, the RuleGrader assessment with `assessed_by`, and the verbatim passage with the matched value marked. The reason field is shared: it is required for Reject and for a non-supporting passage verdict.

**Docs/API:** `specs/api-specification.md` (new assessment row), `specs/frontend-specification.md` (claim-detail decision + passage judgment). Tests: `tests/test_claim_evidence_loop.py` (approve; blank reject 400; reject then approve 409; blank non-support 400; withdrawn support flips a verified claim to `needs_review` with the history code; supports does not verify; agent 403).

**Checks (2026-11-29):** `cd backend && uv run pytest -q` → **247 passed** (exit 0); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `npm run build` → 7/7 pages. The controls were not clicked through in a browser.

## D-053 — Rejection is removal from the working set; edit carries evidence; override is conflict-only

**Date:** 2026-11-29. **Reported:** the `rejected` guardrail was enforced only on `approve`. `edit` and `override` had no rejected check, so a rejected claim could be edited back to `needs_review` and re-approved, contradicting "final for that claim". There was also no way to cite a passage against an existing claim (only manual entry accepted one `evidence_id`), the D-026 override action was callable on any claim rather than on a document disagreement, and withdrawing an evidence support returned the claim to `needs_review` without recalculating the values derived from it.

**Decision:**
1. **Rejected means gone.** `GET /api/products/{id}/claims` hides `rejected` rows unless the caller asks for them (`status=rejected` for the audit trail, or `include_rejected=true`). Every human action on a rejected claim (`approve`, `edit`, `override`, `request-evidence`, `defer`) returns `409` "claim no longer exists". History and `approval_records` remain readable; nothing is deleted; a replacement is a new claim. Reconciliation also stops using a rejected claim as a comparison baseline.
2. **Edit is always the correction path.** `POST /api/claims/{id}/edit` now accepts `evidence_scope` and `evidence_ids` alongside `value`: the operator can fix a manual claim and cite the passage they read by hand when no unit was extracted. Links are only added (append-only history), the added ids are recorded in `claim_status_history` and the audit row, and the claim returns to `needs_review` — an edit never verifies.
3. **Override stays the discrepancy action.** `POST /api/claims/{id}/override` is allowed only when a document conflict exists: an open `claim_conflicts` group containing the claim, or an unresolved `cross_document` change event for the same product and field. Otherwise it returns `409` and points at `edit`. This keeps "replace and verify in one act" tied to a real disagreement (D-026) instead of a general-purpose bypass.
4. **A withdrawn support recalculates.** `assess_claim_evidence` now recalculates dependent calculations when a `verified` claim returns to `needs_review`, exactly as approve and reject do. `recalculate_product` retires an approved calculation when its inputs are no longer all verified: the row is stamped `superseded` and nothing is approved in its place, so the passport cannot keep publishing a derived number its evidence no longer supports. An edit of a previously verified claim recalculates for the same reason.

**Docs/API:** `specs/claim-lifecycle.md` (rejected/edit/override semantics, calculation retirement), `specs/api-specification.md` (claims list, reject, edit, override, assessment rows), `specs/frontend-specification.md` (claim detail). Tests: `tests/test_claim_evidence_loop.py` — reject hides the claim and every action returns 409; edit corrects value/scope and links a hand-found passage; override 409 without a conflict and 200 with one; withdrawing support supersedes the dependent calculation.

## D-054 — V0 is frozen; V1 is the active workstream

**Date:** 2026-11-29. **Owner decision:** V0 is marked done for now, and the engineering rules point at V1.

**Decision:**
1. **V0 is frozen at `main` `17f8a7a`.** Its acceptance suite (AT-001…AT-016) and the rehearsed demo story stay the regression baseline: V0 takes defect, security, and regression fixes only, and no V0 acceptance, fixture, or AT number may be weakened to make a V1 change fit.
2. **Policy 3's condition is satisfied.** "Do not implement V1 AWS infrastructure during the hackathon unless explicitly requested" — the hackathon window closed with V0 shipped and the owner has requested V1, so V1.0 work is now in scope. The V0 application itself remains local-first and must keep running with no AWS account, no remote provider, and local SQLite/Chroma.
3. **AGENTS.md now leads with V1**: current standing, the V1.0→V1.4 roadmap with a gate per phase (from `specs/v1/production-architecture.md`), tenant/role rules, and the V0 rulebook retained where it still binds (provenance, deterministic ownership of approvals, Standard RAG, privacy traps, no autonomous publishing).
4. **The approval guard widens, not narrows.** Policy 10 still binds: no AWS service beyond Lambda and S3, and the open decisions (API Gateway, frontend hosting pattern, managed Postgres hosting/pooling, auth provider, secret mechanism) remain owner sign-offs.
5. **No behavior changed by this entry.** No code, test, fixture, or V0 spec was touched; `specs/v1/` remains documentation until a phase implements it.

**Supersedes:** the blanket form of the hard rule "No AWS work in V0. V1 material lives in `specs/v1/` only" — it now reads as a scope statement about V0, with V1 implementation governed by the phase gates above.

## D-055 — V1 keeps no separate AI memory store and no conversational assistant

**Date:** 2026-11-29. **Scope decision for V1.** Recorded so neither idea is re-proposed as infrastructure: a memory layer (vendor or in-house) and a conversation surface were considered and declined for the V1.0-V1.4 roadmap.

**Decision:**
1. **No separate memory store.** The product's memory is the structured record that already exists: immutable evidence units with page/sheet/row/cell locators and hashes, claims with `claim_status_history` and `approval_records`, change events with schema-validated impact reports, `agent_runs.trace` per investigation, and immutable passport versions. V1.3 makes the retrieval side durable, tenant-scoped, re-indexed and evaluated; nothing may be added that stores model-extracted facts as a knowledge source.
2. **No conversational assistant.** `POST /api/ask` stays the single-turn grounded-answer endpoint it is (retrieval -> rerank -> context selection -> cited answer; `LLM_PROFILE=off` -> search parity), internal-only and cut-first under time pressure (R16, D-006). Multi-turn chat is not a V1 gate, has no durable home before V1.2, and cannot be evaluated before V1.3's retrieval evaluation exists.
3. **Why, concretely:** a model-extracted fact has no locator or hash, so citing it would launder provenance (policy 6) and break AT-001/AT-010; remembering an approval would duplicate state that must stay in the append-only, agent-refusing history (policy 7, D-052/D-053); a remembered value outlives the correction that superseded it, duplicating the version -> needs_review -> recalculate -> supersede path; a similarity store is a new, easily-unscoped surface to prove under AT-017; and model-written memory would put network-dependent state into a suite that must run with no provider configured (R15). A hosted unified memory/RAG API (Backboard.io, evaluated 2026-11-29) was declined for the same reasons plus document egress.

**What would reopen it:** rehearsal evidence that operators need follow-ups the single-turn box cannot serve, or an owner request. Either way it lands behind the existing boundary - read-only, cited, tenant-scoped, memory off/read-only by default, its own profile flag with network-free tests, and a spec change first. The V1 gates in `specs/v1/production-architecture.md` and `AGENTS.md` are unchanged by this entry.

## D-056 — Alembic owns schema changes; startup keeps `create_all` as bootstrap only

**Date:** 2026-11-29. **Mechanism decision for V1.** V1.2 needs a durable `processing_jobs` table, and the ad-hoc `_ensure_change_event_columns` helper in `main.py` cannot express a second change without another hand-written `ALTER`.

**Decision:**
1. **Alembic is the schema-change mechanism from here on.** Revisions live in `backend/migrations/versions/`; `backend/migrations/env.py` resolves the target from `DATABASE_PATH` (environment, then `.env`, then the default), so local, test and deployed databases migrate through one code path. `alembic.ini` holds no URL and no credential. First revision: `0001_processing_jobs`, guarded so a database that already has the table (from `create_all`) upgrades without error.
2. **Startup does not run migrations.** `lifespan` keeps `Base.metadata.create_all(bind=engine)` and `_ensure_change_event_columns(engine)` as a *bootstrap* for a database with no schema, and that is all it is: `create_all` is additive-only and the legacy column helper stays behind an inspection guard. Applying revisions is an explicit step — `uv run alembic upgrade head` — run before the app starts, locally and at deploy.
3. **Why not migrate on startup:** the chain has no baseline for the V0 schema yet, so `upgrade head` on an empty database would create `processing_jobs` and nothing else; `create_all` is still the only complete schema builder and the two must not be conflated. On Lambda, a cold start running DDL races every other cold start and turns schema state into a slow, partial startup; migrations belong to the deploy step, where one runner and a rollback story exist, and a failed migration must fail the deploy rather than a request.
4. **Exit condition, so the bootstrap does not outlive its reason:** once a baseline revision captures the full V0 schema, delete `create_all` and `_ensure_change_event_columns` from `lifespan`, make `alembic upgrade head` the only schema step, and gate it in the deploy. Until then the migration chain carries only incremental changes.

**Verification:** upgrading a copy of `data/demo-snapshot.sqlite` with `DATABASE_PATH` pointed at it preserved every pre-existing table's row count (18 of 18 identical; claims 47, evidence 537, document_versions 9, passport_versions 1, change_events 1) and added only `alembic_version` and an empty `processing_jobs`; `alembic check` reports no pending operations; a second `upgrade head` is a no-op; `uv run pytest -q` → 251 passed and `uv run ruff check .` is clean.

**Docs/specs:** `specs/database-schema.md` (table, invariant 8, migrations note), `README.md` (migration command), `backend/app/main.py` (bootstrap comment), `backend/migrations/` (config, environment, revision), `tests/test_models_schema.py` (expected schema).

## D-057 — Ingestion runs from a durable queue, not from the request's thread

**Date:** 2026-11-29. **V1.2 slice (AT-019).** V0 started ingestion in a `threading.Thread` created by the request, so a restart, crash or redeploy dropped the work and left `document_versions.ingest_status` stuck mid-pipeline with no record of what was lost.

**Decision:**
1. **The row owns the work.** `POST /api/products/{id}/process` writes one `processing_jobs` row per queued version (`kind='ingest'`, `target_id=<version id>`, `idempotency_key='ingest:version:<id>'`) and returns the same `200 {"queued_versions": [...]}` as before. A replay resolves to the same row; explicitly re-enqueueing a failed job restarts that row with its attempts reset, never a duplicate.
2. **Claims are leases.** `claim_next` takes the oldest `queued` row with `attempts < max_attempts` by conditional update (`WHERE id = :id AND state = 'queued'`), stamping `lease_owner`, `lease_expires_at` and `attempts + 1`. Two workers cannot win the same job, and `complete_job` is refused once the caller no longer holds the lease. `recover_expired` returns an abandoned job to the queue, or fails it when its budget is spent, so a worker that dies costs a lease rather than the work.
3. **One consumer in the API process by default.** `JOBS_CONSUMER=true` starts `JobConsumer` in `lifespan`, which is what keeps V0's contract intact: tests and the demo still poll `ingest_status` and never see a queue. `JOBS_CONSUMER=false` leaves the queue to `python -m backend.app.worker`, which builds the same app with the in-process consumer off and runs the same claim loop; `--once` drains and exits for a deploy step or cron.
4. **Retries are bounded and honest.** An attempt that raises is requeued with `last_error` until `max_attempts` (default 3, set from `JOBS_MAX_ATTEMPTS` at enqueue, carried on the row so every consumer agrees), then the job ends `failed` and the version is stamped `failed` with the same message — no poller waits on a version that will never finish. A job whose version no longer exists fails on its first attempt, because retrying cannot help. Pipeline verdicts (`parked`, `unparseable`) are outcomes, not failures.
5. **The pipeline did not move.** The old thread body (parse → extract → link → index → only then `complete`) became `process_version` in `backend/app/ingestion/execution.py`. The queue changes who runs it and under what lease, not what it writes: nothing in the background path approves, verifies or publishes.

**Deliberate limits:** the lease is 1800s with no heartbeat — a large document can outlive a short lease, and a heartbeat thread per job is complexity this slice does not need; a lost lease re-runs the pipeline, which is safe for evidence (insert-only, sha256-keyed) but can duplicate a claim set, to be revisited with Postgres row locks in V1.0. Durable agent-run state and retained traces are the rest of AT-019 and are not in this slice. The vector index is still rebuilt from the database at startup, so it is derived state, not durable state.

**Verification:** `tests/test_v12_durable_jobs.py` (9 tests) covers idempotent enqueue, an exclusive claim with lease-owner-only completion, expired-lease requeue, an exhausted budget ending `failed`, a failed job re-enqueued as the same row, `POST /process` returning 200 with exactly one job row that the consumer completes, `backend.app.worker --once` draining a queue left behind by a stopped server, retry-then-fail stamping the version `failed`, and a vanished version failing once. The full suite and `scripts/demo.sh` are run against the same code.

**Docs/specs:** `specs/architecture.md` (ingestion path), `specs/api-specification.md` (`/process` row and non-blocking note), `specs/document-ingestion.md` (queue step), `AGENTS.md` (V1.2 row), `backend/app/jobs.py`, `backend/app/ingestion/{execution,consumer}.py`, `backend/app/worker.py`, `backend/app/api/routes/process.py`, `backend/app/config.py`, `.env.example`.

## D-058 — Agent investigations are durable jobs, and a crashed run keeps its trace

**Date:** 2026-11-29. **V1.2 slice (AT-019), completing D-057.** The investigation ran entirely inside the request and wrote `agent_runs.trace` only at the end, so a restart mid-loop left a run row with a null trace and an event stuck in `investigating` with no record of what the agent had observed.

**Decision:**
1. **One durable job per event.** `POST /api/change-events/{id}/investigate` enqueues `kind='agent'`, `target_id=<change event id>` under `agent:change-event:<id>`, then *claims that row* with the request's own lease and runs it inline. The response stays synchronous (`200` + `agent_run`, as D-044 established), and the row means a process that dies mid-run leaves recoverable work instead of a lost investigation.
2. **The trace is checkpointed per iteration.** `run_investigation` commits `agent_runs.trace` and `iterations_used` after every tool call, so a killed worker leaves a readable partial trace rather than an empty run.
3. **`interrupted` is a visible outcome.** A retry closes any unfinished run as `outcome='interrupted'` with the error and keeps its trace; the retry writes a new run. The event payload now lists every attempt as `agent_runs` (summaries), and `GET /api/change-events/{id}/agent-runs` returns each attempt with its full trace. The existing `agent_run` field still points at the latest run, so `/change` and its tests are untouched.
4. **Failure returns the event to work.** A failed attempt closes its run, puts the event back to `pending_confirmation` and requeues the job while attempts remain (bounded by `JOBS_MAX_ATTEMPTS`); when the budget is spent the job ends `failed` and the event is still `pending_confirmation`, ready for a human. A report that fails schema/ID validation fails permanently and returns `409`, exactly as before.
5. **No new authority.** The agent still only writes `agent_runs` and `change_events.impact_report`; the flip stays in `apply`, and nothing in the background path approves, verifies or publishes. Re-running after a crash is safe because a report is a recommendation: it creates no claim and no publication, and `apply` is idempotent.

**Why inline execution rather than fire-and-forget:** V0's contract and the `/change` screen expect the investigated event back in one call, and AT-019 asks that the run survive a restart, not that the UI become asynchronous. The job row supplies durability; the synchronous claim supplies the contract. A future async endpoint reuses the same row and consumer without touching the loop.

**Deliberate limits:** a retried attempt replans from the start rather than resuming a half-finished loop — the reads are deterministic and cheap, and resuming would need per-iteration state capture that the six-iteration budget does not justify. Traces are stored as JSON on the run row, which is enough for the screen and for AT-019; shipping them to central logs is V1.4 observability, not this slice.

**Verification:** `tests/test_v12_agent_durability.py` (4 tests) — the endpoint leaves one `agent` job `succeeded` with a readable trace; a crash simulation (claimed job, expired lease, checkpointed partial run, event `investigating`) is recovered to `queued`, re-run, and serves both runs with the partial trace intact; `backend.app.worker --once` finishes an investigation queued by a stopped server; a failing attempt keeps its trace, returns the event to `pending_confirmation`, and ends `failed` after the budget. Full suite 264 passed, `uv run ruff check .` clean, `scripts/demo.sh` PASS.

**Docs/specs:** `specs/api-specification.md` (investigate row + `GET …/agent-runs`), `specs/autonomous-change-impact-agent.md`, `specs/architecture.md`, `specs/database-schema.md` (`agent_runs.outcome`), `specs/v1/production-architecture.md` (V1.2 gate evidence), `AGENTS.md` (V1.2 row), `backend/app/agent/{graph,execution}.py`, `backend/app/jobs.py`, `backend/app/ingestion/consumer.py`, `backend/app/api/routes/change_events.py`.

## D-059 — The baseline migration replaces `create_all`; startup checks the schema

**Date:** 2026-11-29. **V1.0 prerequisite; executes D-056's exit condition.**

**Decision:**
1. **`0002_baseline_v0_schema` is the frozen baseline.** It writes out the 18 tables that predate Alembic as literal DDL, not as `create_all` at run time, so the revision keeps building the V0 shape after the models move on. `0001_processing_jobs` owns the nineteenth: from an empty database `upgrade head` builds all 19 tables plus `alembic_version`, and `alembic check` on the result reports no pending operations.
2. **Every create is guarded.** A pre-Alembic database (the rehearsed snapshot, any local `data/db.sqlite`) already carries these tables; the baseline records history and rebuilds nothing, so no row is touched.
3. **Startup no longer creates or alters anything.** `create_all`, `_ensure_change_event_columns` and the bootstrap are deleted; `lifespan` calls `_require_schema`, which raises one clear error naming the missing tables and the command to run. That is also what keeps a Lambda cold start from racing another on DDL.
4. **Tests build their database with the chain.** `backend/app/schema.py:upgrade_to_head` is called by the conftest fixtures, so the migration is exercised by every test rather than trusted. `scripts/dev.sh`, `scripts/demo.sh` and `backend/seed.py` run it before starting.
5. **Cost accepted:** the suite went from 81s to about 91s because each test database is migrated. Cheaper than shipping a baseline nothing runs.

**Proof:** a fresh database has 20 tables (19 + `alembic_version`) and `alembic check` is clean; `downgrade base` leaves 0 tables and `upgrade head` returns 20; upgrading a copy of `data/demo-snapshot.sqlite` preserved all 18 pre-existing tables' row counts, added only `alembic_version` and an empty `processing_jobs`, and stamped `0002_baseline_v0_schema` with `alembic check` clean on that database too; `uv run pytest -q` → 264 passed; `uv run ruff check .` clean; `scripts/demo.sh` → DEMO: PASS.

**Known issues recorded, not fixed here:** the baseline reproduces V0's foreign-key cycle (`agent_runs` ↔ `change_events` ↔ `reconciliation_assessments`), which makes SQLAlchemy warn on every upgrade and must be broken before Postgres; and `alembic_version` is now part of every database, which `tests/test_models_schema.py` excludes explicitly rather than pretending it is domain schema.

**Supersedes:** D-056 items 2 and 4 — the `create_all` bootstrap and the exit condition it named are now executed.

## D-060 — V1.1 splits in two, and tenancy starts behind a server-resolved principal

**Date:** 2026-11-29. **V1.1 slice (AT-017), first increment.** V1.1 as written bundles two different risks: proving that every query is scoped to the caller's tenant, and binding a real identity provider (an owner sign-off under policy 10). The first is provable today with no account, no provider and no AWS; the second is not.

**Decision:**
1. **Two slices.** *V1.1a* is the authorization spine — a server-resolved `Principal`, the role checks, and scoped lookups/listing — proven locally against two seeded tenants. *V1.1b* replaces the demo resolver with the chosen identity provider, deletes the stub, and re-runs the same isolation tests on the real session.
2. **The tenant can only come from the server.** `backend/app/tenancy.py` resolves a `Principal(tenant_id, role, name, source)` from `request.app.state.principal_resolver` (the seam V1.1b's session plugs into) or, with no provider configured, from the single seeded manufacturer. No header, query parameter or body field participates; a route that needs a product, claim, document, version, evidence unit or conflict calls an ownership helper rather than `session.get`. `TENANCY_MODE=demo` is V0's behaviour (a `source="demo"` principal is unscoped, one tenant); `TENANCY_MODE=enforced` answers `401` when nothing resolved a principal, and that is the mode V1.1b turns on.
3. **Cross-tenant ids answer 404.** A 403 would confirm that another manufacturer's row exists, which is the existence oracle AT-017 forbids. 404 is used for products, claims, claim evidence, documents, evidence units and conflicts.
4. **Roles are enforced per route, server-side.** `manufacturer-admin` publishes (and may do anything a reviewer may); `reviewer` decides claims, assesses evidence, defers, resolves conflicts, recalculates and drives ingestion; `read-only` may only read. Hiding a control in the dashboard is not a control, so every mutating route above checks the principal's role itself.
5. **Scoped in this increment:** product read/preview/publish/recalculate, product claims list, manual claim creation, all seven claim decisions plus evidence assessment, conflict resolution and its list, approval-record list, claim evidence, the evidence picker (including `product_id`), documents list/upload/version confirmation, and `POST /products/{id}/process`. Uploads by a scoped caller must name a product they own; a caller with no product cannot create an unowned document, and the duplicate-hash check is scoped so "already ingested" never confirms another tenant's file.
6. **Deliberately not scoped yet, so AT-017 stays open:** change events and `POST /change-events/{id}/investigate`, calculations listing, reconciliation assessment, research runs, `POST /api/search` and `POST /api/ask` (the BM25 and vector indexes are still rebuilt globally at startup — the largest remaining hole), the dashboard summary, document version history/download, and the agent tools' own reads. Storage keys are still `{version.id}_{filename}` with no tenant prefix; S3 key partitioning is V1.0's object-key decision. `GET /api/passport/{public_id}` stays token-only and tenant-independent by design.
7. **Known limits.** `document_versions.sha256` is globally unique, so two tenants uploading byte-identical files would collide; per-tenant uniqueness arrives with the Postgres migration (D-059). Documents with `product_id IS NULL` are unattributable and therefore invisible to scoped callers. No denormalized `tenant_id` columns exist yet: scoping is by join through `products.manufacturer_id`, and row-level security comes with Postgres rather than as nullable columns with no writers.

**Verification:** `tests/test_v11_tenancy.py` (8 tests) seeds two manufacturers, each with a product, document, version, evidence unit and claim, then installs a resolver for one of them and shows: the other tenant's product, claims, passport preview and claim evidence all answer 404; approving the other tenant's claim 404s and leaves `needs_review`, while approving its own claim verifies it; `/api/documents` and `/api/evidence` list only the caller's rows and another tenant's `product_id` in the picker 404s; `read-only` reads but gets 403 on a decision; `reviewer` gets 403 on publish while `manufacturer-admin` is allowed; a scoped upload without a product is 400 and with a foreign product is 404; and with no resolver installed the app still serves the single tenant (V0 unchanged).

**Docs/specs:** `AGENTS.md` (V1.1 row), `specs/v1/production-architecture.md` (§V1.1a progress), `backend/app/config.py`, `.env.example`, `backend/app/tenancy.py`, `backend/app/api/routes/{documents,claims,review,process}.py`.

## D-061 — Retrieval and change events answer only inside the caller's tenant

**Date:** 2026-11-29. **V1.1 slice (AT-017), second increment.** D-060 scoped products, claims, evidence and documents. Two families still leaked: retrieval (`/api/search`, `/api/ask`, and the indexes behind them) returned every tenant's passages, and change events were addressed by global id with no role check.

**Decision:**
1. **The evidence set is the ceiling.** `tenancy.evidence_ids_for` resolves every evidence id reachable through the caller's products; `/api/search` and `/api/ask` pass it into `search()` as `allowed_evidence_ids`, which is intersected with the product/doc_type filter and can only narrow it. A caller-supplied filter can no longer widen the scope, and an empty set returns no results without consulting the index.
2. **The BM25 rebuild is per manufacturer.** Startup builds one index per tenant (`app.state.bm25_by_tenant`) beside the global V0 index the demo principal still uses; ingestion and research add units to both, and a scoped query with no index yet builds that tenant's lazily. This is not only isolation: a shared index would rank foreign passages against the query before filtering, and a large foreign corpus could crowd a tenant's own results out of the candidate list.
3. **The vector collection stays physically shared, filtered on every query.** Chroma has no tenant namespace yet; its ids are intersected with the same authoritative evidence set, so a result that is not the tenant's is discarded rather than shown. Per-tenant collections/namespaces are V1.3's indexing gate, not this slice.
4. **`/api/ask` checks product ownership before answering.** A foreign `product_id` is 404, and the answer's citations can only come from the tenant's evidence set (the existing citation guard already strips anything outside the retrieved context).
5. **Change events are owned through their document.** `tenancy.owned_change_event` resolves `change_events → documents → products`; list, detail, agent-runs, investigate, apply and resolve answer 404 for another tenant's event, and ownership is checked before body validation so a malformed request cannot reveal that the event exists. Create, investigate, apply and resolve require `reviewer`/`manufacturer-admin`; `read-only` gets 403.
6. **The investigation agent is bound to its event's product.** `ChangeImpactTools(product_id=…)` narrows every read — documents, versions, claims, evidence retrieval, comparisons, the report write, and the BM25 it builds for itself — so a planner-supplied filter cannot pull another product's or tenant's records into a trace or potential report.
7. **One error handler for refusals.** `create_app` maps an uncaught `ReviewError` to its status, so a tenancy or role check raised outside a route's own `try` is a 401/403/404 rather than a 500 (this is what `TENANCY_MODE=enforced` will rely on in V1.1b).

**Still unscoped, so AT-017 stays open:** calculations listing, reconciliation assessment/listing, research runs (`POST /api/research`, its run list, and source-claim creation), the dashboard summary, and document version history/download. Storage keys remain `{version.id}_{filename}`. The public passport route stays token-only by design.

**Verification:** `tests/test_v11_retrieval_change_scope.py` (7 tests) seeds two manufacturers with their own document, version, evidence unit, claim and pending change event, then acts as the second tenant: `/api/search` returns its own evidence and not the other's, a foreign `product_id` is 404, `app.state.bm25_by_tenant` ranks only its own unit, `/api/ask` refuses the foreign product and cites only its own evidence, change events list/read/act inside the tenant only (404 across, 403 for `read-only`), and `ChangeImpactTools(product_id=…)` refuses the other tenant's claim, evidence and document while retrieving its own. Together with `tests/test_v11_tenancy.py` that is 15 V1.1a tests.

**Docs/specs:** `AGENTS.md` (V1.1 row), `specs/v1/production-architecture.md` (§V1.1a progress), `backend/app/{tenancy,main,answer}.py`, `backend/app/retrieval/pipeline.py`, `backend/app/agent/{tools,graph}.py`, `backend/app/ingestion/execution.py`, `backend/app/api/routes/{search,ask,change_events,research}.py`.

## D-062 — The last operator families answer inside the tenant, closing V1.1a's scoping work

**Date:** 2026-11-29. **V1.1 slice (AT-017), third increment.** D-060 and D-061 left five families addressed by global id: calculations, reconciliation assessments, research runs and research source claims, the dashboard summary, and the version history exposed by the document list. Each is now scoped with the same helpers, and the demo path is unchanged.

**Decision:**
1. **Calculations.** `GET /api/calculations` filters by the caller's product ids and 404s on a foreign `product_id`; `GET /api/calculations/{id}` and `POST …/approve` resolve ownership through `calculations.product_id` (404 otherwise), and approving requires `reviewer`/`manufacturer-admin` — a `read-only` operator gets 403. The arithmetic did not change; only who may see and accept a result.
2. **Reconciliation.** List and detail are scoped the same way (`reconciliation_assessments.product_id`); a foreign assessment is 404, not an empty object.
3. **Research.** `POST /api/research` requires a product the caller owns when scoped (400 without one, 404 for a foreign one), because a run acquires documents and an unowned document belongs to nobody. `POST /api/research/sources/{evidence_id}/claims` first resolves the evidence unit through `tenancy.owned_evidence` and the target product through `tenancy.owned_product`, and requires reviewer-or-admin. `GET /api/research` filters runs by the caller's products; runs with a NULL product are unattributable and therefore invisible to a scoped caller, the same rule D-060 set for documents.
4. **Dashboard.** The landing summary composes only the caller's products, documents and versions; conflicts, blocking blocks and the publish gate already derive from those per-product payloads, so they cannot name another tenant's data.
5. **Document version history.** There is no download route in the API; the history an operator sees is the `versions` array on `GET /api/documents`, which is filtered by document ownership (and a document is only listed when its product is the caller's). `storage_key` is therefore returned only for owned documents. Object keys themselves are still `{version.id}_{filename}` with no tenant prefix, and per-tenant S3 key partitioning remains part of V1.0's storage decision — it is not something a request-level filter can fix.
6. **The demo path is untouched.** With `TENANCY_MODE=demo` and no resolver, the principal is unscoped and these routes return exactly what they returned in V0; the dashboard test asserts that unscoped mode still sees both seeded tenants.
7. **The public passport stays token-only.** `GET /api/passport/{public_id}` and its QR image remain tenant-independent by design: possession of the token is the authorization.

**AT-017 after this increment:** every operator read and mutation named in the V1.1 gate is scoped and role-checked. What remains before the gate can be called met is not another family but the trust boundary itself: the real identity provider, deletion of the demo principal and `TENANCY_MODE=enforced` as the deployed default (V1.1b, owner sign-off under policy 10), plus per-tenant vector namespaces (V1.3), tenant-prefixed object keys (V1.0), and the audit trail of role-bearing actions.

**Verification:** `tests/test_v11_remaining_scope.py` (6 tests) seeds two manufacturers with a product, spec document, external research document, claims, a provisional calculation, a reconciliation assessment and a research run, then acts as the second tenant: calculations list/get/approve are limited to its own (404 across, 403 for `read-only`), reconciliation list/detail 404 across, the dashboard names only its own products and counts only its own documents/versions while the unscoped demo sees both, research runs list/act only inside the tenant and a foreign or missing product is refused before any provider call, research source claims 404 on foreign evidence and 403 for `read-only`, and the document list carries only its own documents and versions. That makes 21 V1.1a tests across the three modules.

**Docs/specs:** `AGENTS.md` (V1.1 row), `specs/v1/production-architecture.md` (§V1.1a progress), `backend/app/tenancy.py`, `backend/app/api/routes/{calculations,reconciliation,research,dashboard}.py`.

## D-063 — A claim's citation must point into the caller's own corpus

**Date:** 2026-11-29. **V1.1 slice (AT-017), security fix.** `POST /api/claims/{id}/edit` accepted any evidence id: the claim was ownership-checked, but each cited unit was only checked for *existence*, so an operator could attach another tenant's passage to their own claim and from there render it in review, a passport draft or an agent report. The manual-claim route had the same hole through `evidence_id`, and the evidence assessment route trusted a `claim_evidence` link without asking whose evidence it was.

**Decision:**
1. **`tenancy.require_owned_evidence`** checks every cited evidence id against the caller's tenant and answers 404 for a foreign one — the same no-oracle rule as the rest of the surface.
2. **Edit** resolves the claim, then every id in `evidence_ids`, before calling `review.edit_claim`; a foreign citation changes nothing (the service is never reached).
3. **Assessment** checks both the claim and the evidence unit, so a stale cross-tenant `claim_evidence` row cannot be assessed — the link's existence is not authorization.
4. **Manual claim entry** checks `evidence_id` the same way, because it is the same write path by another door.
5. **Demo unchanged:** with an unscoped principal the checks pass exactly as before, and no V0 test or `scripts/demo.sh` step changed.

**Verification:** `tests/test_v11_tenancy.py` grows three tests: editing with a foreign evidence id is 404 and adds no `claim_evidence` row (then the own-evidence edit succeeds); an assessment of a foreign unit is 404 even with a link inserted by hand, while the own unit assesses; a manual claim citing foreign evidence is 404 while the own citation creates a `needs_review` claim.

**Docs/specs:** `specs/v1/production-architecture.md` (§V1.1a progress), `backend/app/tenancy.py`, `backend/app/api/routes/review.py`.

## D-064 — The V1.0 decision brief exists; the five choices remain the owner's

**Date:** 2026-11-29. **V1.0 planning document, no implementation.** Policy 10 reserves five choices to the owner: API Gateway, the frontend hosting pattern, managed Postgres hosting and pooling, the auth provider, and the secret mechanism. V1.1a has finished the local-provable work and V1.1b is blocked on the auth choice, so the decisions were written up rather than guessed at.

**Decision:** `specs/v1/v1.0-decision-brief.md` records, for each of the five, the need, the alternatives, published costs, the complexity each adds, a recommendation, and the prerequisites measured in V1.1a (the Alembic table-cycle warning; the globally unique `document_versions.sha256` that must become tenant-scoped; RLS needing a denormalized `tenant_id`). Recommendations are Clerk for identity with roles kept server-side, Neon Launch for Postgres with RDS+Proxy as the AWS-only override, Vercel for the frontend, API Gateway HTTP API, and Secrets Manager. **No option was adopted when this entry was written and no code changed.** (Superseded in part: D2–D5 were signed during brief review — D-066, D-067 — and D1 in D-068; the table is no longer empty.)

**Why write recommendations at all:** policy 2 and policy 10 ask for evidence before a consequential change, not for a survey without a conclusion. The brief states one recommendation per decision so the owner can approve or override it in one pass, and every figure is a published list price dated and sourced, not an estimate presented as fact.

**What follows a signature:** one decisions-log entry per signed row naming the chosen option and its constraints, then the V1.0 build in the order D2 → D4 → D5 → D3, with the Alembic-cycle fix and the tenant-scoped unique constraint as the first migration tasks.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (new), `specs/v1/production-architecture.md` (pointer from the open-decisions section).

## D-065 — Enforced-mode coverage for every route, and the metadata cycles are broken

**Date:** 2026-11-29. **V1.1a hardening + V1.0 prerequisite.**

**Enforced mode.** `TENANCY_MODE=enforced` is the contract V1.1b deploys: with no `principal_resolver`, no operator request is served. It was implemented but only exercised indirectly, so a route could have been added without a principal check and nothing would fail. `tests/test_v11_enforced_mode.py` now walks the app's own OpenAPI path set: every registered `/api` path and method must have an entry in the request table, so a new route fails the completeness assertion until it has a case. With enforced mode and no resolver, all 39 operator routes answer **401** — including the multipart upload, the seven claim decisions, change-event investigate/apply/resolve, and the research paths that guard before any provider call. The three deliberately public routes are excluded and separately asserted: `/api/health` is 200 and `/api/passport/{id}` answers 404 (unknown token), not 401, because the token is that surface's authorization.

**Metadata cycles.** `Base.metadata.sorted_tables` and `alembic check` emitted `SAWarning: Cannot correctly sort tables; unresolvable cycles between "agent_runs, approval_records, change_events, reconciliation_assessments"`. Two mutually dependent foreign-key pairs cause it: `change_events.agent_run_id ↔ agent_runs.change_event_id`, and `approval_records.reconciliation_assessment_id ↔ reconciliation_assessments.resolved_approval_id`. One side of each pair is now declared `use_alter=True` with an explicit constraint name (`fk_change_events_agent_run_id`, `fk_approval_records_reconciliation_assessment_id`), so sorting can defer it. No Alembic revision is needed: the constraints themselves do not change, the frozen `0002` baseline still creates them inline, the app never emits metadata DDL (schema is Alembic's), and suppressing the warning was rejected in favour of removing its cause — SQLAlchemy says the warning "may raise an error in a future release".

**Verification:** `Base.metadata.sorted_tables` prints all 19 tables with no warning; a fresh database runs `alembic upgrade head` with no warning and `alembic check` reports "No new upgrade operations detected"; `uv run ruff check .` clean; full suite and `scripts/demo.sh` green (below).

**Docs/specs:** `specs/v1/production-architecture.md` (§V1.1a progress), `specs/v1/v1.0-decision-brief.md` (D2 prerequisite marked fixed), `backend/app/models.py`, `tests/test_v11_enforced_mode.py`.

## D-066 — D2 is Supabase Pro (owner override of the brief's Neon recommendation)

**Date:** 2026-11-29. **V1.0 decision, recorded during brief review.** The owner selected Supabase for managed Postgres, overriding the brief's Neon Launch recommendation. This records the choice and its constraints; no code, dependency or account was touched.

**Decision:**
1. **Supabase Pro ($25/month), not Free.** The Free tier pauses a project after seven days of inactivity, which disqualifies it as a preview or demo environment; Pro includes daily backups retained for seven days, 8 GB disk per project and the pooler.
2. **Two connection paths.** The Lambda application connects through Supavisor's transaction-mode pooler; Alembic migrations use the direct/session connection. Transaction pooling does not preserve the session-level behaviour migrations depend on and needs care with prepared statements, so migrations must not run through the pooled port.
3. **RLS stays a follow-on.** Supabase exposes Postgres RLS directly, but the prerequisite is unchanged: denormalize `tenant_id` onto tenant-owned tables and set `app.tenant_id` per transaction. The vendor does not remove that work.
4. **Migration rehearsal is weaker than the alternative.** Neon's copy-on-write branches were the reason for that recommendation; with Supabase, rehearsal runs against a throwaway project or a restored backup. The Alembic cycle fix (D-065) and the tenant-scoped `document_versions.sha256` uniqueness remain the first migration tasks.
5. **D1, D3, D4 and D5 remain open.** D2 was the only row decided here.

**Why the override is recorded rather than debated:** the two managed options differ by about $5/month at pilot size and both satisfy the boundary (SQLAlchemy behind a connection string, no vendor API in business logic). The owner's vendor preference is the deciding factor, and the constraints above are what keeps the choice reversible.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (D2 recommendation and sign-off row).

## D-067 — D3, D4 and D5 overridden: Next.js and the API on Lambda, secrets in GitHub Actions

**Date:** 2026-11-29. **V1.0 decisions, recorded during brief review.** Three owner overrides of the brief's recommendations. Documentation only; nothing is provisioned.

**D3 — frontend hosting is Next.js on Lambda.** The owner chose the Lambda pattern over Vercel. The implementation is an OpenNext-class adapter with static assets in S3 and CloudFront in front. This is **not** a Lambda-only deployment: the adapter requires CloudFront, and if ISR/revalidation or the tag cache is used it may also require DynamoDB and SQS. Those are policy-10 services that the Vercel option would not have needed, so they are called out for explicit approval rather than assumed. Same-origin routing (`/api/*` through CloudFront to the API function) is the reason to put both behind one CDN — it keeps the session cookie working without cross-site CORS. The adapter is the fragile part: each Next.js major upgrade is an adapter-compatibility exercise.

**D4 — API entry is Lambda Function URLs.** No API Gateway. Custom domains and path routing come from CloudFront (already needed by D3); throttling is only reserved concurrency (≈ 10 × concurrency requests/second, excess 429), with no per-route limits or WAF at the entry point. Rate limiting therefore stays an application concern for V1.4. The 6 MB synchronous payload limit is not binding because uploads go direct to S3 via presigned URLs. Adding HTTP API later remains additive.

**D5 — secrets are GitHub Actions secrets.** Values are injected into the Lambda environment at deploy; there is no runtime fetch, so one function cannot read another environment's secrets. Required controls: GitHub OIDC federation to an AWS role (no long-lived AWS keys), a protected production environment with required reviewers, and `lambda:GetFunction`/`GetFunctionConfiguration` restricted to the deploy role and break-glass operators, because environment variables are readable by anyone holding that permission. Rotation is a redeploy (rotate the Supabase password → update the secret → deploy) and the audit trail is GitHub's, not CloudTrail's. Accepted residual risk: a function-config reader can read the database credential, and rotation is manual.

**Policy-10 status after these rows:** API Gateway is no longer required (one fewer service), while **CloudFront** — and **DynamoDB/SQS** if ISR or tag caching is enabled — become required by D3 and need the owner's explicit approval before implementation. No new service is used until that approval is recorded.

**Still open:** D1 (auth provider), which blocks V1.1b. D2 was recorded as Supabase Pro in D-066.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (D3/D4/D5 recommendations, cost table, sign-off rows).

## D-068 — D1 is Supabase Auth, and two stale status lines are corrected

**Date:** 2026-11-29. **V1.0 decision recorded during brief review; documentation only.**

**D1 — Supabase Auth.** The brief recommended Clerk; the owner selected Supabase Auth and asked whether Firebase Auth would be better. Supabase Auth is the better fit and is recorded as the choice.

1. **Why not Firebase:** it is a second vendor whose users live outside the Postgres we are already adopting for D2, it also has no manufacturer/organization primitive (custom claims must be set through the Admin SDK), and its advantages — mobile SDKs, phone auth — do not serve a B2B dashboard. Supabase Auth keeps identities in the D2 database and exposes `auth.uid()` for the RLS work D2 requires.
2. **Roles and membership stay ours.** Supabase has no organization primitive, so a `memberships` table (`user_subject` → `manufacturer_id`, `role`) is the source of truth and `Principal` is built from it. This is the same design the Clerk option would have used; the provider never supplies authorization.
3. **JWT verification is local.** The Lambda verifies the Supabase-issued JWT with the project signing secret — one more value in the GitHub Actions secret store (D5). No auth call per request; tests and local development keep using `principal_resolver` and `TENANCY_MODE=demo`, so the suite stays network-free.
4. **SSO and MFA are plan-dependent** and not assumed: email/password, magic link, OAuth and TOTP are core, while SAML SSO availability must be confirmed when V1.1b is implemented.
5. **Nothing about enforcement changes.** The JWT establishes identity; role checks and tenant scoping remain exactly as V1.1a built and tested them.

**Corrections made with this entry.** Two statements had gone stale as the rows were signed: the brief's compute note still said neither Lambda-shaped option was selected (D3/D4 now select both), and D-064 still said the sign-off table was empty (D2–D5 are recorded in D-066/D-067, D1 here). Both are corrected in place; the brief's compute note now also names the still-outstanding CloudFront/DynamoDB approval from D-067.

**What V1.1b now needs before implementation:** a Supabase project with the auth provider enabled, the JWT signing secret in the GitHub Actions store, and the `memberships` table plus its migration. The provider work is behind the existing seam, so it lands without touching claim, evidence or publication authority.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (D1 recommendation, cost table, sign-off row), `AGENTS.md` (V1.1 row).

## D-069 — Hackathon deployment scope: free frontend, Lambda credit for the API, Supabase Free

**Date:** 2026-11-29. **Scope decision for the event, recorded during brief review.** The owner is building solo and wants the frontend free; a **$100 Lambda credit** is available. This records the stack for the hackathon submission. The production-posture rows (D-066, D-067, D-068) stay in the record for after the event and are not deleted.

**Decision:**
1. **Frontend: Vercel Hobby, $0.** Native Next.js with no adapter work, which is the whole point of dropping Next-on-Lambda for the event. Caveat: the Hobby plan is personal/non-commercial, acceptable for a hackathon submission; before any commercial launch, move to Pro ($20/seat) or swap to Cloudflare Pages (free, commercial-friendly).
2. **API: Lambda Function URL, $0 at demo volume**, covered by the $100 AWS credit. No API Gateway and no CloudFront. S3 is AWS as well: at demo volume (hundreds of documents, a few GB) it is pennies, inside the credit if the credit is general and trivially billed if it is Lambda-only. CloudFront and DynamoDB/SQS are deferred for effort and policy-10 approval, not for cost — at this volume both would round to zero.
3. **Database and auth: Supabase Free**, one project for Postgres and Auth, with a daily keep-alive so the seven-day inactivity pause cannot take the demo down. One month of Pro ($25) is the fallback if judging makes the pause unacceptable.
4. **Secrets: GitHub Actions**, OIDC to an AWS role, deploy-time environment variables (D-067).
5. **Storage: S3 for documents and published artifacts only**, accessed with presigned URLs; no static hosting, no CDN. Pennies at demo volume and outside the Lambda credit.
6. **Deferred for the event:** CloudFront, DynamoDB/SQS, Next-on-Lambda, RLS, tenant-scoped `sha256` uniqueness, per-tenant vector namespaces, V1.3 and V1.4. None of these weakens the isolation evidence: the 27 V1.1a tests run against the application layer.

**Budget for the event:** $0 (Lambda within the credit, Supabase Free, Vercel Hobby, GitHub Actions), plus pennies of S3. The only charge worth considering is one month of Supabase Pro at $25.

**Order of work:** V1.1b (Supabase JWT resolver + `memberships` migration behind the existing seam) → Lambda packaging and Function URL → S3 presigned upload/download → the V0 vertical slice on that stack. `TENANCY_MODE=demo` stays the local default and `scripts/demo.sh` must keep passing at every step.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (§Solo-hackathon profile).

## D-070 — CloudFront approved; the frontend is a static export, so no DynamoDB

**Date:** 2026-11-29. **Hackathon deployment decision (owner request).** The owner asked for CloudFront on the frontend without DynamoDB. Both are satisfied, because the app has no server-side rendering to run: every page under `frontend/app` is a `"use client"` component, there are no route handlers, no middleware, no `next/image` optimisation and no ISR.

**Decision:**
1. **CloudFront is approved** under policy 10 for the frontend distribution, with S3 as the private origin (OAC) and `/api/*` routed to the Lambda Function URL. At demo volume it is within the free tier, so it adds nothing to the budget.
2. **No DynamoDB and no SQS.** Those exist in the Next-on-Lambda pattern only to hold the ISR/revalidation and tag caches. A static export has neither, so the services are not needed and are not approved.
3. **No Next server runtime.** `next build` emits `out/`, deployed with `aws s3 sync` plus an invalidation; CloudFront answers SPA routes with `index.html` on 403/404.
4. **The public passport URL survives.** `/passport/<public_id>` cannot be a static page per id, so the route becomes a static shell that reads the id from the query string, and a **CloudFront Function rewrites `/passport/<id>` to `/passport/?public_id=<id>`**. Printed passports, QR codes and backend-generated `qr_target` keep pointing at `/passport/<id>`; only the internal dashboard links and the local dev URL move to the query form.
5. **Same-origin API.** With `/api/*` behind the same distribution, `NEXT_PUBLIC_API_BASE` becomes empty and the browser calls `/api/...` on its own origin — no cross-site CORS and no SameSite cookie work.

**Work this implies (not yet done):** `output: "export"` in `next.config.ts`; move `app/passport/[public_id]/page.tsx` to `app/passport/page.tsx` reading `useSearchParams` inside a Suspense boundary; update the three internal links and the Playwright passport spec to the query form; write the CloudFront Function and deployment notes. Estimated as a small slice, and reversible to Vercel Hobby if it proves fiddly.

**Docs/specs:** `specs/v1/v1.0-decision-brief.md` (§Solo-hackathon profile, compute note).

## D-071 — Supabase setup details: JWKS verification, session-pooler migrations, Data API off

**Date:** 2026-11-29. **Refines D-066/D-068 where the provider's current behaviour differs from what the brief assumed.** Setup procedure: `docs/supabase-setup.md`.

**Decision:**
1. **JWT verification uses the project's JWKS, not a shared secret.** Projects created after 2025-10-01 sign access tokens asymmetrically, so the API verifies with `https://<ref>.supabase.co/auth/v1/.well-known/jwks.json` and a cached key set, passing `audience="authenticated"` and the project issuer. This removes the JWT signing secret that D-068 expected to keep in GitHub Actions; a long-lived shared secret is only the fallback for a project still on the legacy symmetric system. The V1.1a seam is unchanged: verification produces a subject, the `memberships` row produces the tenant and role, and `role` in a Supabase token (`"authenticated"`) is never treated as our role.
2. **Alembic uses the session pooler (port 5432), the application uses the transaction pooler (port 6543).** The direct connection is IPv6-only without the paid IPv4 add-on, and GitHub Actions runners are IPv4-only, so the brief's "direct connection for migrations" would fail in CI. The shared pooler is IPv4 on every plan.
3. **Transaction mode constraints are code requirements:** prepared statements off (`prepare_threshold=None` with psycopg3) and no session state held across statements.
4. **The Data API (PostgREST) is disabled.** It would expose the `public` schema over HTTP with the publishable key, and RLS is deferred (D-070); with no RLS every table would be world-readable to anyone holding the key. The app uses Postgres through SQLAlchemy and does not need PostgREST.
5. **Frontend keys are publishable only.** `sb_publishable_...` in the bundle; the `sb_secret_...` key is not needed by this project and is never placed in `.env`, the bundle or CI.

**Still outstanding for the implementation:** URL-aware engine and Alembic env (SQLite default preserved), `psycopg[binary]`, the `memberships` revision, the resolver, and tenant-scoped `document_versions.sha256` uniqueness.

**Docs/specs:** `docs/supabase-setup.md`, `specs/v1/v1.0-decision-brief.md`.

## D-072 — V1.1b identity slice: memberships, JWKS resolver, DATABASE_URL behind the SQLite default

**Date:** 2026-11-29. **Implementation of D-068/D-071's credential-free half.** Branch `v1.1b-supabase-auth`, not yet merged: the phase gate still needs a real Postgres run and the tenant-scoped `sha256` change.

**What landed:**
1. **`memberships`** (model + `0003_memberships` revision): `user_subject` UNIQUE, `manufacturer_id` FK, `role` CHECK against the three roles, `email` for display. It is the only source of tenant and role. The unused V0 `users` stub is superseded and reads nothing.
2. **`backend/app/authn.py`**: `SupabaseTokenVerifier` verifies a bearer token against the project's JWKS (ES256/RS256 only, `aud` and `iss` required, `exp`/`sub` required) with a cached key set; `build_resolver` turns it into the `app.state.principal_resolver` V1.1a expects; `principal_for` maps the verified subject to a membership row. `TokenClaims` carries only `subject` and `email`, so the provider's `role` claim cannot reach an authorization decision — a signed token claiming `manufacturer-admin` still resolves to its row's `read-only` (tested).
3. **Wire-up is opt-in by configuration.** The resolver is installed only when `SUPABASE_URL` is set; without it the app keeps the demo principal, so the suite and `scripts/demo.sh` stay network-free and credential-free.
4. **`DATABASE_URL`** (settings, engine, Alembic): Postgres through the Supabase transaction pooler with prepared statements off and a 2-connection client pool; migrations use the URL directly and skip SQLite batch mode. `DATABASE_PATH` remains the default and the only target in V0 environments.
5. **Tests:** `tests/test_v11b_membership_auth.py` (14) — 401 without a token, 401 for an unknown subject, tenant supplied by the row and a guessed foreign id answering 404, read-only refused on write and publish, reviewer writing but not publishing, locally signed token accepted, wrong audience and expired token rejected, the token's own role claim unable to grant a role, and the CHECK constraint refusing an unknown role.

**Evidence:** `uv run pytest -q` → 305 passed; `uv run ruff check .` clean; fresh `alembic upgrade head` + `alembic check` → "No new upgrade operations detected"; `bash scripts/demo.sh` → DEMO: PASS.

**Still open for the V1.1b gate:** run the suite against a real Postgres database; make `document_versions.sha256` tenant-scoped; tenant-prefixed S3 object keys and per-tenant vector namespaces; flip the deployed default to `TENANCY_MODE=enforced`; frontend sign-in with the publishable key and bearer transport.

**Docs/specs:** `specs/database-schema.md` (§memberships), `docs/supabase-setup.md` §6, `AGENTS.md` V1.1 row.

## D-073 — The schema runs on Postgres: baseline FK ordering, opt-in harness, gate evidence

**Date:** 2026-11-29. **The first real migration of the project against Supabase Postgres** (D-066/D-071), and the fix it forced.

**What broke, and why:** `0002_baseline_v0_schema` created its tables in list order with inline foreign keys. SQLite accepts a reference to a table that does not exist yet — it does not enforce references — so the order never mattered. Postgres rejects it, and the first `alembic upgrade head` failed twice: `agent_runs → change_events`, then `approval_records → claims`.

**Fix (D-065's cycle work extended to the migration):**
1. The baseline now creates tables through `METADATA.create_all(bind, checkfirst=True)`, which sorts by dependency and keeps the pre-Alembic guard (an existing table is recorded, not rebuilt over live rows).
2. The two genuine cycle edges — `agent_runs.change_event_id` and `approval_records.reconciliation_assessment_id` — are emitted as `ALTER TABLE … ADD CONSTRAINT` **after** every table exists, on Postgres only, with the names the models already use. SQLite omits them (the pragma is off there; `create_all` from the models still declares them).
3. `upgrade_to_head()` accepts a URL as well as a path; `MIGRATION_DATABASE_URL` (session pooler) takes precedence over `DATABASE_URL` (transaction pooler) inside `migrations/env.py`.

**Harness:** `TEST_POSTGRES_URL` is an opt-in for the suite. When set, the autouse fixture migrates that URL, points `DATABASE_URL` at it, and truncates the public schema between tests (`alembic_version` kept). Unset, nothing changes: SQLite, credential-free, as every default run and CI uses.

**Evidence (real project, `us-east-1`, Postgres 17.12):**
- `select 1` through both poolers (6543 and 5432).
- `alembic upgrade head` → 21 tables including `memberships`, `alembic_version = 0003_memberships`.
- `alembic check` → "No new upgrade operations detected".
- `TEST_POSTGRES_URL=… pytest tests/test_postgres_smoke.py tests/test_v11b_membership_auth.py` → **15 passed**; the smoke test asserts `engine.dialect.name == "postgresql"` first, then drives manual claim → approve → publish → public passport → republish over HTTP.
- Default `uv run pytest -q` → **305 passed, 1 skipped** (the Postgres smoke test skips without the URL).
- A sentinel row inserted before a Postgres run was gone afterwards, proving the run used that database rather than silently falling back to SQLite.

**Known limitation, recorded rather than hidden:** the V0 and V1.1 acceptance suites seed through raw `sqlite3` helpers (`tests/extraction_helpers.connect()`), so they cannot run against Postgres without a fixture rewrite. They stay on SQLite; Postgres coverage is the smoke test plus the V1.1b identity suite, which use the ORM and HTTP only.

**Still open for the V1.1b gate:** tenant-scoped `document_versions.sha256`, tenant-prefixed S3 object keys, per-tenant vector namespaces, `TENANCY_MODE=enforced` as the deployed default, and frontend sign-in.

**Docs/specs:** `docs/supabase-setup.md` §6, `AGENTS.md` V1.1 row, `specs/database-schema.md`.

## D-074 — SQLite keeps its inline cycle FKs; an exported DATABASE_PATH outranks DATABASE_URL

**Date:** 2026-11-29. **Corrects D-073.** Two defects found while reviewing it, both caught by the repo's own commands.

**1. SQLite lost two foreign keys.** D-073 removed `agent_runs.change_event_id` and `approval_records.reconciliation_assessment_id` from the baseline's table definitions and re-added them only on Postgres, so every migration-built SQLite database was missing constraints the models still declare. Fixed: the baseline now attaches those two constraints inline (via `append_constraint`, idempotent per process) and creates tables in list order on SQLite, exactly as V0 did; Postgres keeps the dependency-sorted path and the deferred `ALTER TABLE … ADD CONSTRAINT`. Verified by reflecting a freshly migrated SQLite file: both columns carry a foreign key, 21 tables. `tests/test_models_schema.py` gained a regression test that builds its own SQLite file through the migration chain, so the assertion holds in both run modes.

**2. A script's DATABASE_PATH was being ignored.** With `DATABASE_URL` in `.env`, `demo.sh` exported a throwaway `DATABASE_PATH` that Alembic now honoured (D-073) while the app still preferred the URL — so the demo wrote to Supabase and then asserted against an empty local file. It failed on `net_mass_kg`. Fixed in two places: `migrations/env.py` treats an exported `DATABASE_PATH` as an explicit SQLite request, and `Settings` nulls both URLs when `DATABASE_PATH` is exported, so the app and the words around it agree. The Postgres test fixture drops `DATABASE_PATH` before setting `TEST_POSTGRES_URL`. Re-run: `scripts/demo.sh` → DEMO: PASS.

**Incident note:** between D-073 and this fix, one `demo.sh` run against the remote database would have been possible; the failure above is why it did not pass silently. No repository data was touched, and the throwaway demo rows live in the Supabase project the owner is still setting up.

**Evidence:** `uv run pytest -q` → 306 passed, 1 skipped; Postgres run (`TEST_POSTGRES_URL`) → 15 passed; `bash scripts/demo.sh` → DEMO: PASS; `uv run ruff check .` clean; fresh SQLite `alembic upgrade head` → 21 tables with both cycle FKs.

**Docs/specs:** `docs/supabase-setup.md` §10 (password rotation), `specs/database-schema.md`.

## D-075 — `document_versions.sha256` is unique per tenant, not globally

**Date:** 2026-11-29. **Closes the last schema blocker for a second tenant.** V0's rule — "same bytes = same version" — was global, so the first manufacturer to upload a supplier certificate made that file un-uploadable for every other tenant, and the insert failed as a database error rather than a clean answer.

**Design:** a unique constraint can only see its own row, and the tenant is two joins away (`documents → products → manufacturers`). So the tenant is **denormalized** onto `document_versions.manufacturer_id` (nullable FK), set by the two paths that create versions — the upload route and the research service — from the owning product. The constraint becomes `UNIQUE (manufacturer_id, sha256)`; the global unique on `sha256` is dropped. This is the same denormalization the brief already anticipated for row-level security.

Unowned documents (V0 demo noise, `product_id` NULL) have a NULL tenant and therefore sit outside the constraint. Only the unscoped demo principal can create one; a scoped upload requires a product, so anything a real tenant creates carries its tenant.

**Migration `0004_tenant_scoped_sha256`:** adds the column, backfills existing rows through the join, drops `document_versions_sha256_key`, adds `fk_document_versions_manufacturer_id` and `uq_document_versions_tenant_sha256`. Postgres does this in place; SQLite cannot drop a table-level UNIQUE, so it uses one `batch_alter_table` rebuild with the pre-change shape as `copy_from` (omitting the old uniqueness is what removes it). Downgrade restores the global rule and fails loudly if cross-tenant duplicates exist rather than deleting data.

**Application change:** the duplicate check in `POST /api/documents/upload` was already tenant-scoped for a scoped caller; what was missing was the database agreeing, so a legitimate second-tenant upload returned a 500 from `IntegrityError`.

**Evidence:**
- SQLite: fresh `alembic upgrade head` → `document_versions` carries `manufacturer_id`, `uq_document_versions_tenant_sha256`, `fk_document_versions_manufacturer_id`; `alembic check` clean.
- Postgres: head `0004_tenant_scoped_sha256`, `document_versions_sha256_key` gone, the new unique and FK present; `alembic check` clean.
- `tests/test_v11b_tenant_sha256.py` (3): two tenants store the same bytes and get different documents; one tenant's repeat upload answers `already_ingested` with one version stored; the database itself refuses the same-tenant duplicate and accepts the other tenant's copy.
- `tests/test_models_schema.py::test_document_version_sha256_is_unique_per_tenant` replaces the global-uniqueness assertion.
- `uv run pytest -q` → **309 passed, 1 skipped**; Postgres run (`TEST_POSTGRES_URL`) → **18 passed**; `bash scripts/demo.sh` → DEMO: PASS; `uv run ruff check .` clean.

**Still open for the V1.1b gate:** tenant-prefixed S3 object keys, per-tenant vector namespaces, `TENANCY_MODE=enforced` as the deployed default, frontend sign-in.

**Docs/specs:** `specs/database-schema.md` §document_versions, `AGENTS.md` V1.1 row.

## D-076 — Object keys are tenant-prefixed

**Date:** 2026-11-29. **Closes the storage half of AT-017.** `storage_key` was `{version_id}_{filename}` — one flat namespace — so a path could not tell you whose bytes it was, a bucket listing mixed every manufacturer, and object-level isolation depended entirely on the database row being scoped.

**Design:** the key starts with the owning manufacturer id: `{manufacturer_id}/{version_id}_{filename}` for uploads (research pages keep their `research/` segment: `research/{manufacturer_id}/{version_id}_{name}`). Unowned V0 demo documents land under `unowned/`. The prefix comes from the same product the version belongs to, so it cannot disagree with the row that scopes the version, and `document_versions.manufacturer_id` (D-075) already carries the tenant for the unique constraint.

Rows written before this decision keep their old keys: `storage_key` is an opaque locator, so old and new keys are read the same way and no data move is needed. The prefix becomes a hard boundary when the S3 migration lands (presigned URLs scoped to a prefix), which is why it is done now rather than with that move.

**Ingestion fix:** `_filename_for_version` used to strip a leading `{version_id}_`; it now takes `Path(storage_key).name` first, so a prefixed key still parses to the same filename.

**Evidence:** `tests/test_v11b_tenant_sha256.py` asserts both tenants' identical uploads get keys under their own id prefix and that the bytes exist at those distinct paths; `tests/test_p3_privacy_suite.py` now searches the upload tree recursively, so a retained privacy trap cannot hide behind a prefix. Full suite **313 passed, 1 skipped**; demo PASS.

## D-077 — Per-tenant vector collections, and no demo principal behind a real provider

**Date:** 2026-11-29. **Closes the retrieval half of AT-017 and the enforced-default item of the V1.1b gate.**

**Vector namespaces.** The vector leg shared one Chroma collection; a scoped query was protected only by the authoritative evidence-id set applied after the search. A missing filter in a future route would have turned that into a cross-tenant read, and a foreign corpus could dominate the candidate list before filtering (the same recall hole the per-tenant BM25 indexes removed in D-061). `VectorIndex.for_tenant(tenant_id)` now returns a cached view over its own collection, `evidence_units_tenant_{id}`: writes go to the tenant's collection (ingestion and research, alongside the global one the demo principal still uses) and reads pick the collection from the resolved principal's tenant, threaded through `/api/search`, `/api/ask` and the change-impact agent's `search_documents` tool. At startup `prime_tenant_vectors` fills a cold tenant collection from Postgres (count-checked, upsert), because the vector store is a derived index and a fresh process would otherwise serve scoped queries against nothing.

**Enforced default.** `TENANCY_MODE=demo` is only safe because no provider is configured: the principal is one seeded tenant. With `SUPABASE_URL` set, falling back to it would serve that tenant to any caller, so `create_app` now refuses to start when `SUPABASE_URL` is set and `tenancy_mode` is not `enforced`. Local development and the suite are unaffected (no provider configured, demo stays the default); the deployed Lambda sets `TENANCY_MODE=enforced` in its environment.

**Evidence:** `tests/test_retrieval_indexing.py::test_vector_index_tenant_views_are_separate_collections` (one tenant's id never appears in the other's collection; the unscoped collection stays untouched); `tests/test_v11b_enforced_default.py` (demo+provider raises, enforced+provider starts and installs the resolver, demo without a provider stays available). Full suite **313 passed, 1 skipped**; ruff clean; demo PASS.

**Still open for the V1.1b gate:** frontend sign-in — the published frontend has no auth surface, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` is not configured, and `lib/api.ts` still hardcodes `PRODUCT_ID`, so a signed-in tenant's product cannot be chosen yet.

## D-078 — Frontend sign-in: a client-side Supabase session, and the product from the dashboard

**Date:** 2026-11-29. **Closes the last V1.1b gate item.** The operator UI had no auth surface and pinned `NEXT_PUBLIC_PRODUCT_ID`, so an enforced API would refuse every call and a second tenant had no way to reach its own product.

**Session.** `@supabase/supabase-js` (the publishable key, sign-in only) is wrapped by `lib/supabase.ts` (client singleton, `authConfigured` when both `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` are set) and `lib/session.tsx` (`SessionProvider`: reads the stored session, subscribes to `onAuthStateChange`, exposes `signIn`/`signOut`). The access token is handed to `lib/api.ts`, which adds `Authorization: Bearer …` in one place for both `call` and `callMultipart` — a new surface cannot forget the header. The token is the only credential the browser holds; tenant and role still come from the server resolving `memberships`, and the browser never queries Postgres.

**Gate.** `RequireSession` wraps the four operator routes (`/`, `/evidence`, `/change`, `/research`); `/passport/{public_id}` stays public by design. With no Supabase pair configured the gate renders its children untouched, so V0's demo surface and the E2E suite are unchanged. A session that is not yet read shows "Checking your session…" instead of a sign-in flash. `SessionBadge` shows the email and the sign-out control in the navigation.

**Product.** `lib/product.ts` holds the active product (memory + `localStorage`, `NEXT_PUBLIC_PRODUCT_ID` only as fallback), and the dashboard seeds it from `/api/dashboard`'s product list, falling back to the tenant's first product when a stored id is not in the list. The workspace gains a product selector when the tenant has more than one. Sign-in clears the stored id, because a product picked in another tenant's session must not survive; the dashboard re-seeds it. `useActiveProductId` subscribes to the change event so every surface re-reads with the new id.

**Configuration (names only in `frontend/.env.example`):** `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `NEXT_PUBLIC_API_BASE`, `NEXT_PUBLIC_PRODUCT_ID` (demo fallback). Values go in `frontend/.env.local` — gitignored by `.env*.local` — and, because `NEXT_PUBLIC_*` is inlined, in the build environment of any static export. The backend side must be configured too: `SUPABASE_URL` plus `TENANCY_MODE=enforced` (D-077 refuses the combination of a provider and demo tenancy), and each user needs a `memberships` row.

**Evidence:** `npm run lint` clean; `npm run build` compiles (7 routes, `/passport/[public_id]` still dynamic); `npm run e2e` → **10 passed, 1 skipped** with no Supabase configured, which is the demo path staying intact. **Not verified:** an actual sign-in against the live project — there is no publishable key in this workspace and no seeded membership, so the form and the bearer round-trip are compiled and unit-shaped but not exercised end to end. Seeding one manufacturer user and pasting the key is the remaining evidence step.

## D-079 — Demo data is seeded through the API, never written as rows

**Date:** 2026-11-29. Standing up the Postgres project left the tenant with a product and nothing else, so every operator surface was empty. The data that makes the story work — evidence units, claims, conflicts, calculations, a published passport — cannot be hand-written: a fabricated claim or evidence passage would break policy 6 (provenance), and the reconciliation, publish gate and calculation engine only produce their rows by running.

**Design:** `scripts/seed_demo_data.py` drives the app's own HTTP surface through `TestClient`, in one process, against the configured `DATABASE_URL`:

1. `run_seed` creates the manufacturer and product if they are missing (the same seed the demo uses).
2. The seven-document Avonbrook corpus and the parked noise file are uploaded through `POST /api/documents/upload`, drained with `POST /api/products/{id}/process`, and the versions are waited on.
3. The review acts are the demo's: approve one claim per passport block, resolve the net-mass conflict to the spec-sheet value, enter the purchase line items, recalculate.
4. Publish, then store a second version of the spec sheet (same logical document, one appended PDF comment so the bytes differ) — which is what opens the change event the Change Impact Center shows.
5. Run one external research query so that surface has a run and its evidence, degrading to `provider_off` if nothing answers.

The app instance runs with `tenancy_mode=demo` and no provider: seeding is local data work, not a tenant request, and every row still carries the seeded manufacturer, so a signed-in operator of that tenant sees it. `SEED_LLM_PROFILE` defaults to `mock`, keeping seeding free and deterministic. Re-running is safe: already-stored bytes answer `already_ingested`, approvals and the conflict resolution are guarded by their current state, and the revision is skipped once a second version exists. An upload only queues a version, so both the corpus and the revision are drained explicitly.

**Bounded, and self-checking:** a third-party research provider must not hold the run open, so the research step is wall-clock bounded twice — `web_research_timeout_seconds=10` / `web_research_max_results=2` on the app instance, and `SIGALRM` around the call itself (120 s), after which the run degrades with a printed reason instead of hanging. The drain watches every stored version (`wait_for_all`), not only this run's ids, because a re-run may inherit a version an earlier run left queued. Publishing is skipped when the product already answers `GET /api/passport/{public_id}`, and `verify()` reads exactly the endpoints the four operator surfaces and the buyer page call (dashboard, product summary, documents, claims, conflicts, assessments, calculations, evidence picker, hybrid search, change events, research listing, public passport, QR PNG) and fails the run with `SEED: FAIL` on any empty answer. The script logs the target kind ("Postgres" / "SQLite <path>") and never the URL, which embeds the password.

**Evidence:** the script ran against the live project and produced 10 documents (7 corpus, the parked noise file, 2 research sources), 11 versions (the queued revision included), 88 claims, 4 conflicts, 32 reconciliation assessments, 3 approved calculations, 2 change events and one published passport version `3c3886b26c1d4ab0b1ed821f7c17d87a`; research run #1 returned `ok` with 2 sources from nimble. `SEED: PASS` on all 13 surface checks, and the five pages were then loaded against the same Postgres data at a demo-mode backend: workspace (6/25 fields, 24%, 4 conflicts, QR), `/evidence` (publish readiness "would publish" on all four blocks, 88 claims, conflicts, assessments, approved calculations), `/change` (both events — the confirmed revision v1→v2 and the cross-document contradiction), `/research` (run #1, provider nimble) and `/passport/<public_id>` (version 1, 24%, three Verified values plus recycled content, carbon per kg, and the estimated 2.982 kg CO2e per part).

## D-080 — A credential cannot be printed: Settings masks, and one script grants membership

**Date:** 2026-11-29. The seed run logged `seeding database: <full DATABASE_URL>`, and that string carries the database password, so the password reached a terminal transcript and a `/tmp` log (both since deleted; the password is being rotated). The lesson is not "do not print that variable" — a rule remembered per call site is a rule that fails — but that the object which holds the credential must not be printable in the clear.

**Design:**

1. `Settings.mask_credentials` replaces the password in a connection string with `***` and leaves user, host, port and database readable, because knowing which database a process opened is what makes a log line useful. Values that are not URLs with a password (a SQLite path) pass through unchanged.
2. `Settings.__repr_args__` masks `DATABASE_URL`/`MIGRATION_DATABASE_URL` and any string field whose name says it is a credential (`openrouter_api_key` prints as `***`). Overriding `__repr_args__` covers `repr()`, `str()` and `print(settings)` at once, which is exactly the set of paths a logger, a traceback and a hand-written print use. The attributes and `model_dump()` are untouched, so `db.py` still connects with the real URL.
3. `Settings.database_target` is the one-line, safe rendering scripts print instead of formatting their own. The seed script now uses it.
4. `scripts/grant_membership.py --user <uuid> --email <address> [--manufacturer 1] [--role reviewer]` creates the `memberships` row that turns an Auth subject into `(tenant, role)`. It is idempotent (created / updated / unchanged), refuses a non-UUID subject and an `@`-less email, corrects a changed role in place rather than inserting a second row, and prints the masked database target.

**Evidence:** `repr(Settings())` against the real `.env` prints both pooler URLs as `postgres.<ref>:***@aws-2-us-east-1.pooler.supabase.com:…` with the password absent (`openrouter_api_key` masked too) while `settings.database_url` still holds the real value. `tests/test_settings.py` asserts no rendering of a settings object with a known password contains it, that the masked shape is what remains, that the API key is masked, and that a SQLite target prints as its path; `tests/test_grant_membership.py` asserts create-then-unchanged, an in-place role correction leaving exactly one row, that the granted row is what `principal_for` resolves (and an unlisted subject resolves to nobody), and that a bad subject or email exits non-zero. The CLI was run twice on a throwaway SQLite database (`created`, then `unchanged`, one row) and once with a bad UUID (exit 1).

## D-081 — The Postgres test harness refuses a database it was not told is disposable

**Date:** 2026-11-29. `TEST_POSTGRES_URL` is the opt-in Postgres run, and between tests the harness truncates every table in `public`. After D-079 seeded the real project, one mistyped environment variable would have emptied the tenant's documents, evidence, claims and published passport, quietly — a truncate succeeds silently and reports nothing.

**Design:** `tests/postgres_harness.py` provides `assert_test_database(url)`, which fails closed unless the database is explicitly marked, in one of two deliberate ways: its name contains `test` (`postgres_test`, `aiforgeiq_test`, `TEST_DB`), or the run sets `TEST_POSTGRES_ALLOW_TRUNCATE=1`. A name or a per-run switch rather than a marker table, because the harness must not have to write to a database before it knows it may destroy it. The refusal message names the database and both ways forward, and never the URL — a guard that quoted the connection string would repeat the mistake D-080 exists to prevent.

**Where it runs:** `pytest_configure` (before any fixture, migration or test), and again inside `_truncate_postgres` as a last-resort check on the TRUNCATE itself. The first attempt put the check in the autouse fixture; `pytest.exit` from fixture setup surfaced as an internal-error traceback with `KeyError` in pytest's `tmp_path` stash (exit 1), so the refusal moved to `pytest_configure`, where it is a clean `Exit:` line and exit status 2.

**Evidence:** with `TEST_POSTGRES_URL` set to this project's session-pooler URL, `pytest -q tests/test_postgres_smoke.py` prints `Exit: TEST_POSTGRES_URL refused: database 'postgres' is not marked as a test database, and this harness empties every table between tests…` and exits 2; the seeded rows are untouched afterwards (12 documents, 88 claims). `tests/test_postgres_truncate_guard.py` covers the refusal, the absence of the credential in the message, three test-named URLs (including upper case), the escape hatch and its refusal of `0`/`false`/empty, an unnamed database, and that `database_name` reads the database rather than the host.

## D-082 — A decision records the session that made it, and the demo tenant gets a neighbour

**Date:** 2026-11-29. V0 had no accounts, so `review.ensure_human_actor` defaulted every audit row to `"operator"`. With real memberships that is a false record: two reviewers produce identical rows, and a caller could sign an approval with anyone's name by putting it in the request body. §V1.1a listed "the audit trail of role-bearing actions" as the second thing still open before AT-017 could be called met.

**Design:**

1. `tenancy.actor_for(principal, requested)` returns the resolved identity whenever a session principal exists — the verified email from the token, else the subject — and only falls back to the request's `actor` for the demo principal, which has no identity to record. Routes resolve the principal once and pass `actor_for(...)` into the review module; the body's `actor` can no longer name a decision.
2. Applied to every mutating decision: manual claim entry, approve/reject/edit/override/request-evidence/defer, evidence assessment, conflict resolution, calculation approval, research-sourced claim creation, change-event acknowledgement, and publication. The manual evidence link's `assessed_by` also stops being the literal `"operator"`.
3. `ensure_human_actor` is unchanged. Where no session exists (V0 demo mode), the body's actor still reaches it, so the agent-actor refusal (AT-016) behaves exactly as before — the guard is about the *kind* of actor, the new rule is about the *identity* of a human one.
4. The audit row still carries no role. Recording `reviewer` vs `manufacturer-admin` needs a column and a migration; it is left open deliberately rather than half-done in a JSON blob nobody queries.

**Second manufacturer (isolation on real rows):** `scripts/seed_demo_data.py` now also seeds `manufacturer 2` — "Northline Instruments (Example) Ltd." with product `NLI-410` — through the API, acting as that tenant's admin via a resolver the script installs for the duration of the seeding calls (the same seam the tests use; no tenant ever comes from the request). Its document is the same public supplier datasheet tenant 1 holds, which is legal precisely because `document_versions` uniqueness is per tenant (D-075) and the stored key is tenant-prefixed (D-076). The run then asserts, with two server-resolved principals, that each tenant gets `404` on the other's product, claims and search target, that each document list holds only its own versions, and that every stored key starts with `{tenant}/` or `research/{tenant}/`. This is the data the AT-017 gate demonstration needs; it is not the gate itself.

**Evidence:** `tests/test_v11b_actor_audit.py` (6 tests) — two sessions approve two claims and land as two distinct actors, a body `actor` of `operator` is overridden by the session, a reviewer is recorded as the reviewer, the publish route hands the session identity to the record, the agent refusal still fires in demo mode, and an unnamed principal falls back instead of recording an empty string. The full backend suite is green (334 passed, 1 skipped). Seeding the real project: `SEED: PASS` on 20 checks — the 13 surface checks plus 7 isolation checks (`tenant 2 cannot read tenant 1's product / claims / search`, its document list is its own, and both directions of the document-list and key-prefix checks), with manufacturer 2 seeded at `NLI-410` alongside tenant 1's 14 documents and 88 claims.

**Extended for the gate (same day):** tenant 2 now also carries a **published passport version** (`public_id 3995c81bf26f421ea09516e4331fd016`, v1) and a **change event** (#3, from a second immutable version of its datasheet), so the AT-017 probes have real rows on both sides of the boundary for all six families — products, claims, documents/evidence, retrieval, passport versions and change events. Reaching publish needed a verified claim in each block: the datasheet supplies materials and sustainability, while `product_name` and `country_of_manufacture` are entered through the manual-claim path, approved, then recalculation and publish run as the operator. Publishing is guarded and the revision is skipped once a second version exists, so a re-run reports `already published` and `revision already stored`. The run now asserts 12 isolation properties and prints `SEED: PASS` on 25 checks (13 surface + 12 isolation) against Postgres.

## D-083 — Demo passwords were set by a bcrypt update in `auth.users`, and the AT-017 gate was demonstrated with the resulting sessions

**Date:** 2026-11-29. **Supersedes:** nothing. **Context:** the three seeded accounts existed in `auth.users` with a bcrypt hash, were confirmed and mapped to memberships, yet GoTrue answered `400 invalid_credentials` for the passwords the owner typed; a bcrypt comparison in the SQL editor proved the stored hash was a different password (`false`), not a configuration fault. `.env` holds only the publishable key, so the Admin API was not available to the agent, and the dashboard's reset path sends mail to `.example` addresses that cannot receive it.

**Decision:** set the demo passwords with `update auth.users set encrypted_password = crypt('<pw>', gen_salt('bf'))`, run by the owner in the SQL editor and then by the agent for the remaining accounts at the owner's request, with the demo password `example`.

**Why it is acceptable here:** GoTrue verifies the column with bcrypt, and `pgcrypto`'s `crypt(..., gen_salt('bf'))` produces the same 60-character shape, so the update authenticates through the normal password grant — verified by a 200 token response for all three accounts and a populated `last_sign_in_at`, not by inspecting the row.

**Cost and limits:** this bypasses GoTrue's own update path, so it writes no `auth.audit_log_entries` row and applies no password policy; it is a local-demo device only. Rotate the passwords before the project is shared, and use the Admin API or the dashboard whenever a secret key is configured. The direct write is also why the earlier "the password is right" assumption had to be tested against the hash rather than argued.

**Evidence:** password grants for `admin@avonbrook.example`, `reviewer@avonbrook.example` and `admin@northline.example` all answer `200` with `expires_in 3600`; `last_sign_in_at` is set on all three; the AT-017 probe then ran with those tokens — 25 PASS · 0 FAIL · 2 SKIP (two admins) and 26 PASS · 0 FAIL · 1 SKIP (reviewer vs tenant 2), recorded in `specs/v1/production-architecture.md` §V1.1 gate evidence.

## D-084 — API Gateway HTTP API replaces the Lambda Function URL as the API entry point; the S3 + CloudFront static export stands

**Date:** 2026-11-29. **Owner-approved under policy 10.** **Supersedes:** D-070 item 1 (the `/api/*` origin only) and the D4 sign-off row in `specs/v1/v1.0-decision-brief.md`. D-070 items 2–5 stand unchanged: no DynamoDB, no SQS, no Next server runtime, the CloudFront Function that preserves `/passport/<id>`, and a same-origin API.

**Decision:** one CloudFront distribution with two origins. The default behavior serves the static export from a private S3 bucket through OAC; `/api/*` goes to an **API Gateway HTTP API** (`ANY /{proxy+}`, Lambda proxy payload format 2.0, `$default` stage with auto-deploy) fronting the `aiforgeiq-api` Lambda. No Lambda Function URL is created. **API Gateway is now an approved policy-10 service**; CloudFront was already approved (D-070), and no other service is added — no DynamoDB, no SQS, no ECR, no EventBridge.

**Rationale.** The dashboard needs one origin and a domain: a session that works without cross-site CORS, a stable Supabase callback URL, and a route to a custom domain. A Function URL offers none of those (no native custom domain, throttling only by reserved concurrency), and putting CloudFront in front of it we would still be hand-rolling routing and per-path behaviour. HTTP API is $1.00/million requests — ≈$0.10/month at the 100,000-request planning workload — and gives throttling, stages and a domain natively. CloudFront is inside its free tier at this volume, so the whole entry path costs less than a dollar.

**What it costs, accepted with the choice.** A 30 s integration timeout (the API Lambda's 29 s fits) and a 10 MB request payload. Uploads therefore never traverse API Gateway: the file goes `presign → S3 → ObjectCreated → aiforgeiq-ingest`, which also keeps long parsing off the request path. One more deploy resource (integration, route, stage) exists to manage, and a custom domain needs an ACM certificate in `us-east-1` while the distribution's origin stays in `us-east-2`.

**Considered and rejected the same day: Next.js on a Lambda Function URL.** Every page under `frontend/app` is a `"use client"` component — no route handlers, middleware, `next/image` or ISR — so a Node Lambda would exist to serve static files with no CDN cache, no custom domain, and one invocation per `/_next/static` chunk; `/passport/[public_id]` would need an adapter to resolve a route the CloudFront Function resolves without any server. The static export also removes the only Node runtime from the system: Python 3.13 is the only runtime deployed.

**Evidence:** `specs/v1/lambda-s3-setup.md` (console values, IAM, CloudFront Function, verification list); `handler.py` provides the Mangum entry point API Gateway invokes. Nothing was created in an AWS account as part of this entry — it records the approval and the configuration to apply.

## D-085 — Document bytes go through a storage boundary; the Lambda entry points boot once per container

**Date:** 2026-11-29. **Supersedes:** nothing. Implements the storage half of V1.0 and the packaging half of D-084.

**Decision:**

1. **`backend/app/storage.py`** defines a `Storage` protocol (`prepare`, `read`, `write`, `delete`, `exists`) with two implementations: `LocalStorage` (the `UPLOAD_DIR` tree, V0's behaviour) and `S3Storage` (one private bucket, `ServerSideEncryption="AES256"` on every object). `build_storage(settings)` picks S3 when `S3_BUCKET` is set and the local tree otherwise, so the suite, `scripts/demo.sh` and the `LLM_PROFILE=off` path still need no AWS account or credentials.
2. **Call sites name a key, never a path.** Uploads (`api/routes/documents.py`), the ingestion read and its privacy-discard (`ingestion/pipeline.py`), and research-page storage (`research/service.py`) all go through `app.state.storage`. `app.state.upload_dir` is still set for the tests that assert the local tree, but no business logic builds a path from it.
3. **Both backends share two rules**, because both are AT-018 properties rather than S3 trivia: a key must be relative and may not traverse (`..`, a leading `/`, a backslash or a drive letter is refused before any backend sees it), and a missing object is `FileNotFoundError` from either backend, so ingestion has one "storage read error" branch.
4. **`handler.py`** (repository root) exposes `api_handler` (Mangum) and `ingest_handler` (S3 `ObjectCreated` → resolve key → `enqueue_ingest` → drain). Both build the app **once per container at import time** and enter the lifespan explicitly, with `Mangum(app, lifespan="off")`: the lifespan does the schema check, the BM25 rebuild from Postgres and the per-tenant index construction, which Mangum's per-request lifespan handling would pay for on every request. The in-process consumer is off in both (`Settings(jobs_consumer=False)`) because a Lambda must not own a polling thread.
5. **`ingest_handler` treats the notification as a hint.** A key with no `document_versions` row is logged and dropped (S3 can deliver before the upload's transaction commits), and a redelivered event cannot start a second run because `enqueue_ingest` is keyed `ingest:version:<id>` (AT-019).

**Limits recorded rather than discovered later.** The boot-time BM25 rebuild must fit inside Lambda's 10 s init budget at 50,000 evidence units — unmeasured, and the reason the API function's cold start is a V1.3 item. Zip packaging must be measured against the 250 MB unzipped limit with `chromadb`/`onnxruntime` and `pymupdf` in the set; a container image would need ECR and a fresh policy-10 approval. `POST /api/products/{id}/process` still enqueues without invoking the ingest function — the S3 event covers uploads, and the asynchronous `lambda:InvokeFunction` call is not written.

**Evidence:** `uv run ruff check .` → clean; `uv run pytest -q` → 353 passed, 1 skipped. The first full run after `uv sync` hit one transient `chromadb.errors.InternalError: error communicating with database: Resource temporarily unavailable (os error 35)` in `test_zero_provider_boot.py::test_upload_pipeline_runs_without_any_network_client`; the test passed 3/3 in isolation and the full suite passed on re-runs. The cause was found the same day and fixed in D-086 (the Chroma client was never closed), so the flake is closed rather than tolerated.

## D-086 — The Chroma client is closed at lifespan exit, which is why the suite stopped running out of threads

**Date:** 2026-11-29. **V0 defect fix.** **Supersedes:** nothing.

**Symptom.** Full suite runs failed intermittently on `test_zero_provider_boot.py::test_upload_pipeline_runs_without_any_network_client`, with two different errors across runs: `RuntimeError: can't start new thread` and `chromadb.errors.InternalError: error communicating with database: Resource temporarily unavailable (os error 35)`. The test passed 3/3 in isolation, which is what made it look like flakiness rather than a defect.

**Cause.** Every `create_app()` builds a `VectorIndex`, which opens a `chromadb.PersistentClient`. Chroma registers each client's *system* in a process-wide cache keyed by the persist path and releases it only when the last client using that path closes; `lifespan` disposed the SQLAlchemy engine and the research provider but never the Chroma client. Each test gets a fresh `tmp_path`, so each boot registered a new system — hundreds over a full run, each holding SQLite connections and the Rust bindings' OS threads. Python's `threading.active_count()` does not see those threads, so nothing looked wrong until the process hit the OS limit and thread creation started failing.

**Fix.** `VectorIndex.close()` calls `Client.close()`, which decrements the shared refcount and stops the system when this was its last user. Tenant views (`for_tenant`) share the root's client and carry `_owns_client = False`, so they are no-ops here and closing twice is safe. `main.py`'s lifespan calls it in `finally`, before `engine.dispose()`. `handler.py` is unaffected by design: a Lambda container boots once and never exits its lifespan.

**Evidence.** Measured with fresh persist directories in two separate processes, 12 boots each, counting `SharedSystemClient._identifier_to_system`:

```
without close() boots=12 cached_chroma_systems=12
with close()    boots=12 cached_chroma_systems=0
```

Three consecutive full runs after the change: `uv run pytest -q` → 353 passed, 1 skipped (74.1 s, 77.2 s, 70.8 s), and `uv run ruff check .` clean. No retrieval behaviour changed, and no acceptance test was edited, skipped or weakened: the fix is a resource release in the teardown.

## D-087 — Uploads go browser → bucket on a presigned PUT, and sha256 is still recomputed on ingest

**Date:** 2026-11-29. **Implements** V1.0's upload half and the `/process` dispatch named as open in D-084/D-085. **Supersedes:** nothing.

**Why.** API Gateway caps a request at 10 MB and a buffered Lambda at 6 MB, while the planning workload allows 25 MB files. Multipart-through-the-API therefore cannot carry the real corpus, and the V0 acceptance path would have had to shrink its files or bypass the deployed API. The bytes have to go straight to the private bucket.

**Decision:**

1. **`POST /api/documents/presign`** allocates the `document_versions` row and its tenant-prefixed key *before* any bytes exist, then returns a time-limited `PUT` URL. The key is the server's, never the browser's, so a client cannot choose where its bytes land. Refusals commit nothing: `already_ingested` and `needs_confirmation` come back before a row is kept, and `db.rollback()` runs on every non-`created` path.
2. **The decision order is shared.** `_plan_upload` is now the single implementation of "already ingested / needs confirmation / created", used by both the multipart route and the presigned one, so the two cannot drift into different answers for the same bytes. `_allocate_version` is split out of the old `_store_version` so a key can exist before the write.
3. **Auth is checked before configuration.** Presign answers `401` to an unauthenticated caller in `enforced` mode; whether a bucket exists is not probeable from outside. With no `S3_BUCKET` (local development, the whole suite) it answers `503` and the dashboard falls back to multipart — the documented local answer, not a failure.
4. **Server-side integrity.** The browser computes sha256 and declares it (60 s of `crypto.subtle`); `ingest_version` recomputes the digest over the stored bytes and, on a mismatch, discards the object, marks the version `failed` with both prefixes and never parses it. Evidence from the wrong file is worse than no evidence. A row whose sha256 is empty adopts the computed digest (the multipart path already stated it).
5. **`/process` nudges the ingest function.** `backend/app/dispatch.py` invokes `INGEST_FUNCTION_NAME` with `InvocationType="Event"`; unset means `in_app` (V1.2's consumer, unchanged locally). It never raises — the job rows are already committed, so a failed nudge reports `failed` and the operator can press the button again.

**Limits accepted.** A presigned `PUT` cannot pin `Content-Length`, so the size check is advisory at presign time and binding at ingest (sha256 mismatch or a parse failure). The signature omits `ContentType` and `ServerSideEncryption` to avoid `SignatureDoesNotMatch` 403s from a header the client must echo; the bucket's default SSE-S3 still encrypts presigned writes. A row whose browser never completes the `PUT` stays `queued` and visible in the dashboard — the honest state, not a phantom success. URL lifetime is `PRESIGN_EXPIRES_SECONDS` (900 s).

**Evidence:** `tests/test_v10_presign.py` — 8 tests: the `503` without a bucket creates no row; a presigned allocation returns a PUT URL, a tenant-prefixed key that matches the row, `queued` status and **no bytes on disk**; identical bytes dedupe; a known title asks for confirmation and stores nothing; a file over `MAX_UPLOAD_BYTES` is refused `413`; a malformed digest is refused `400`; tampered bytes fail ingestion, are deleted, and record a sha256 error; and dispatch is a no-op without a function name. `test_v11_enforced_mode.py`'s route table now includes the new route, so it is covered by the 401 sweep. Full suite: `uv run pytest -q` → 362 passed, 1 skipped; `uv run ruff check .` clean; `npm run lint` and `npm run build` clean (the dashboard's `uploadDocument` is now async with the multipart fallback).

## D-088 — The Lambda package ships BM25-only, because the full dependency set measures 610 MB against a 250 MB ceiling

**Date:** 2026-11-29. **Owner-approved** (option 2 of the packaging decision he was given: remove the weight rather than add a service). **Supersedes:** the "one shared zip" assumption in `specs/v1/lambda-s3-setup.md` §8. **Records** a temporary retrieval degradation in `specs/rag-pipeline.md`.

**Why.** D-084/D-085 named the zip as the plan and left the size unmeasured. Measured, it fails: `backend/.venv/lib/python3.13/site-packages` is **610 MB** against Lambda's **250 MB** unzipped limit. `chromadb` is 4.1 MB of code but drags in `onnxruntime` (80 MB), `kubernetes` (74 MB — a package this service never uses), the Rust bindings (49 MB), `grpc` (40 MB) and `numpy` (24 MB), ≈295 MB in all. `pymupdf` 2.x adds 110 MB and, since 2.x, `onnxruntime` as a declared dependency. The sanctioned fallback, a container image, needs **ECR** — a policy-10 service that has not been approved. The owner chose the alternative that adds no service.

**Decision.**

1. **`VECTOR_INDEX`** (`chroma` default, `off`): `backend/app/retrieval/indexing.py::build_vector_index` returns a `NullVectorIndex` when off. `NullVectorIndex` mirrors `VectorIndex`'s `add`/`search`/`for_tenant`/`count`/`close` surface, accepts writes and answers every query with no candidates, so `pipeline.search` fuses one ranking instead of two and no read path branches on which index it holds. `main.py` and the agent's lazy `_vector()` both build through the same function.
2. **`chromadb` moved inside `VectorIndex.__init__`.** A module-level import would have made the flag useless: the package is only absent from the deployment if nothing imports it at boot.
3. **Two packages, one requirement set each.** Both exclude Chroma. The API excludes `pymupdf` (parsing happens in the ingest function); ingest adds `pymupdf` installed **`--no-deps`** because its 2.x metadata pulls `onnxruntime` for a layout feature this parser never loads, and drops `qrcode[pil]`/`webrouter` (passport QR and research are API concerns). Package metadata (`*.dist-info`, 43 MB) and `pymupdf/layout` (50 MB) are stripped from the archive.
4. **The §8 recipe is corrected.** It said `cp -r backend handler.py /tmp/lambda/`, which copies `backend/.venv` (631 MB) plus caches and `data/`; the package is now `handler.py`, `backend/__init__.py` and `backend/app` copied by name.
5. **Both deployed functions set `VECTOR_INDEX=off`.** `.env.example` carries the name with the local default.

**Measured sizes (2026-11-29, `--python-platform x86_64-manylinux_2_28 --python-version 3.13`):**

| Package | Unzipped | Zipped | Files |
| --- | --- | --- | --- |
| `aiforgeiq-api.zip` | **179 MB** | 61 MiB | 5,834 |
| `aiforgeiq-ingest.zip` | **202 MB** | 75 MiB | 4,654 |

Both fit. Both exceed the 50 MB `--zip-file` limit, so deployment uploads each to the documents bucket's `deploy/` prefix and calls `update-function-code` with `--s3-bucket`/`--s3-key`.

**What it costs.** The deployed search is lexical only: paraphrase and synonym queries that share no tokens with a passage fall outside BM25's reach, so recall is lower than the hybrid V0 serves locally. Everything else is intact — RRF still runs, `StandardReranker` still scores, citations are still checked against the selected set, provenance is untouched, and `/api/ask` still answers. This is the cut documented as cut #1 in `specs/rag-pipeline.md` §Cut order, taken deliberately and with an exit criterion rather than discovered in production.

**Exit criteria.** V1.3 puts vectors in Postgres (pgvector) behind the same index surface; the dense leg returns there and `off` retires. If the hybrid must return sooner, a container image on ECR is the alternative, and that is a fresh policy-10 decision.

**Evidence.** `tests/test_v10_bm25_only.py` — 2 tests: with `VECTOR_INDEX=off` an ingested corpus answers `GET /api/search?q=recycled content` from BM25 alone and `app.state.vector_index` is a `NullVectorIndex`; and, in a subprocess whose meta-path finder refuses `chromadb`, the API's whole import graph loads and `build_vector_index("off", …)` answers with nothing created on disk. The `--no-deps` and layout-strip choices were measured, not assumed: `import pymupdf` and `parse_document` on a fixture PDF (1 unit) and XLSX (9 units) succeed with `onnxruntime` blocked, and again from a copy of the 110 MB package with `layout/` deleted (60 MB). Full suite: `uv run pytest -q` → **364 passed, 1 skipped**; `uv run ruff check .` → clean. Not verified: the Linux wheel set was measured and listed but not executed — the manylinux `pymupdf` still has to import under AL2023 on the first real invocation, which §8 flags as the remaining unknown.

## D-089 — The pilot's documents bucket carries a `-b` suffix, because bucket names are global and the intended one was held elsewhere

**Date:** 2026-11-29. **Supplements:** §1 of `specs/v1/lambda-s3-setup.md`. **Supersedes:** nothing.

**What happened.** The deployment was driven from a workstation whose `default` AWS profile is `arn:aws:iam::668302078505:user/aiengineer` — a different account from the console session (`029678959482`) that owns the Lambda functions. The first run therefore created `aiforgeiq-docs-029678959482-us-east-2` and uploaded both packages **in the wrong account**, then failed at `update-function-code` with `Function not found`. The bucket name was right and the account was not: nothing compared the caller's identity to the console's before writing.

**Cleanup.** That bucket held exactly the two packages uploaded minutes earlier — two object versions, listed before deletion — and was emptied and deleted, returning `668302078505` to its prior state. Deleting it did **not** free the name: S3 answered `CreateBucket` with `OperationAborted: a conflicting conditional operation is currently in progress against this resource` for several minutes afterwards. That is the behaviour to expect when a global name is reclaimed, and it is why the deployment did not simply wait.

**Decision.** The pilot bucket is **`aiforgeiq-docs-029678959482-us-east-2-b`**, created in `029678959482` with all four public-access blocks, versioning and SSE-S3 default encryption, and the role's inline `aiforgeiq-api-access` policy rewritten against its ARN. The suffix is a deployment detail, not a naming rule: a fresh environment uses the canonical name in §1.

**Rules this adds**, each of which cost a step to learn: a deploy runs as the account that owns the functions, so `aws sts get-caller-identity` comes first and the account is compared before anything is written; `$B` must live in one shell session, because a new tab expands it to nothing and `s3://$B` silently becomes `s3://`; and a bucket rename is also an IAM change, because the S3 resource ARNs in the execution role name the bucket literally.

## D-090 — Stripping `*.dist-info` left psycopg version-less, and SQLAlchemy refused the DBAPI

**Date:** 2026-11-29. **Supplements:** §8 of `specs/v1/lambda-s3-setup.md`. **Amends:** the "strip all package metadata" step and the size table in D-088.

**Symptom.** The first invocation of `aiforgeiq-api` in `029678959482` — with `DATABASE_URL` configured and the package otherwise loading — died during init inside `sqlalchemy/engine/default.py::_check_minimum_dbapi_version`, raising `InvalidRequestError` before any route ran. `INIT_REPORT Init Duration: 3613.33 ms`, `Max Memory Used: 149 MB`: imports, the model layer and the app factory all worked, and only the engine construction failed.

**Cause.** D-088 removed every `*.dist-info` to buy 43 MB. `psycopg/version.py` is four lines that read `importlib.metadata.version("psycopg")` and fall back to `__version__ = "0.0.0.0"` on `PackageNotFoundError`. SQLAlchemy's `postgresql+psycopg` dialect declares `minimum_dbapi_version = (3, 0, 2)` and refuses a DBAPI below it. Reproduced off Lambda without guessing: the venv's packages on `PYTHONPATH` with no `*.dist-info` report `psycopg 0.0.0.0` and raise the identical `InvalidRequestError`; adding back only `psycopg-3.3.9.dist-info` restores `3.3.9` and `create_engine` succeeds.

**Decision.** Both packages keep `psycopg-*.dist-info` and `psycopg_binary-*.dist-info`; every other `*.dist-info` is still stripped. §8's `find` now excludes `psycopg*`, and §8 gained a step 3a that asserts `metadata.version('psycopg')` resolves **inside** each built package. The check exists because this failure is invisible everywhere else: the app boots happily on SQLite, so it survives local testing, unit tests and a clean Lambda import, and only appears when a Postgres URL is present on a deployed function.

**Cost.** 14 files and ~140 KB of metadata per package: api **179.1 MB** unzipped / 60.7 MiB zipped / 5,848 files, ingest **201.2 MB** / 74.9 MiB / 4,668 files. Both still clear the 250 MB ceiling.

**Rule this adds.** Metadata is not dead weight when a package reads its own version through `importlib.metadata` — and the packages most likely to do it are the ones whose version a dialect gates on. Strip `*.dist-info` only after checking what reads it, and assert the survivors in the build rather than in production.

## D-091 — The E2E suite pins its own environment, and the frontend deploy is a two-pass sync

**Date:** 2026-11-29. **Supplements:** `scripts/e2e_backend.sh`, `frontend/playwright.config.ts`, `scripts/cloudfront_passport_rewrite.js`, `scripts/deploy_frontend.sh`; §7 of `specs/v1/lambda-s3-setup.md`. **Supersedes:** nothing.

**Problem.** `npm run e2e` passed only with the environment overridden by hand, and the two causes lived in different processes. The backend read a developer's `.env`: `SUPABASE_URL` with `TENANCY_MODE=enforced` builds the real token resolver, which refuses the demo principal, so the suite's own fixture upload answered `401`. The frontend read `frontend/.env.local`: `NEXT_PUBLIC_SUPABASE_URL` plus the publishable key make `authConfigured` true, so the four operator routes rendered a sign-in gate and every assertion waited out its 20 s budget. `DATABASE_URL` was never part of it — the script exports `DATABASE_PATH`, and `Settings._explicit_path_wins` discards the URL.

**Decision.** The suite pins both sides itself rather than inheriting either. `e2e_backend.sh` exports empty `SUPABASE_URL`, `S3_BUCKET`, `INGEST_FUNCTION_NAME` and `TENANCY_MODE=demo`; Playwright's webServer env exports empty `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. An exported value outranks both `.env` and `.env.local`, and an empty string is what makes a provider *absent* rather than differently configured. A suite that inherits a deployment's configuration is not testing the local contract, and the failures it produces point at the wrong subsystem: a `401` reads as an auth bug, a 20 s timeout reads as a slow page.

**Deploy mechanics.** `scripts/deploy_frontend.sh` syncs `frontend/out` twice: everything with `--delete` under `public,max-age=31536000,immutable` (`_next/static` is content-hashed), then HTML and the route `.txt` payloads with `public,max-age=0,must-revalidate`. `--delete` runs only on the first pass, so a deploy never leaves the site without its HTML; invalidation is a single `/*`. It refuses an account other than `EXPECTED_AWS_ACCOUNT` (D-089's rule), and `DRY_RUN=1` prints the plan without touching S3.

**Evidence.** A Node harness over `scripts/cloudfront_passport_rewrite.js` runs 12 cases — `/passport/<id>`, `/passport/<id>/`, bare `/passport`, `/evidence`, `/evidence/`, `/`, `/change`, a hashed `_next/static` asset, `/404.html`, `/api/health`, `/api/passport/<id>/qr.png` — all pass. `bash -n` is clean on both scripts. `npm run e2e` with **no** environment overrides: **10 passed, 1 skipped** (exit 0). One assertion had to accept the trailing slash `trailingSlash: true` produces (`knowledge.spec.ts` → `toHaveURL(/\/evidence\/?$/)`); it still asserts the same route, so nothing was weakened to make it pass.

## D-092 — `AllViewer` forwards the viewer's `Host`, so an API Gateway origin answers 403

**Date:** 2026-11-29. **Corrects:** §7 of `specs/v1/lambda-s3-setup.md` (which said `AllViewer`). **Supersedes:** nothing.

**What happened.** The first end-to-end call through the distribution, `https://d3shv1r8etvbar.cloudfront.net/api/health`, returned `403 {"message":"Forbidden"}` while `/`, `/evidence/` and `/passport/not-a-real-id` all answered `200`. The body identified the author: that JSON is API Gateway's, not S3's XML, so the request had reached the API and the API had refused it.

**Cause.** The `/api/*` origin request policy was `AllViewer`, which forwards *every* viewer header including `Host`. API Gateway HTTP API rejects a request whose `Host` is not its own domain, answering `403 Forbidden`. The static paths were unaffected because the S3 origin does not care about `Host`. The failure mode is misleading: a 403 at the edge reads like an auth problem, and the fix is nowhere near the tokens.

**Decision.** `/api/*` uses **`AllViewerExceptHostHeader`** — the managed policy that forwards `Authorization`, query string, headers, cookies and body but leaves `Host` to CloudFront. §7 is corrected in place, with the reason, rather than silently changed.

**Why not "no origin request policy".** That is the other failure: CloudFront strips `Authorization`, so every operator route answers `401` instead of `403`. Both wrong policies fail, and they fail in different subsystems' voices — which is why §7 now states both.

**Evidence.** After the change: `/api/health` → `200 {"status":"ok"}` through the distribution; `/` → `200`; `/evidence/` → `200` (the 403→`/index.html` custom error response doing its job); `/passport/not-a-real-id` → `200` (the CloudFront Function rewriting to `/passport/index.html?public_id=…`). The bucket is private and reached only through OAC, so these 200s also confirm the OAC policy is what authorises CloudFront, not a public bucket.

## D-093 — A deployment build must not inherit `.env.local`, so the export is built by a script

**Date:** 2026-11-29. **Supplements:** §7 of `specs/v1/lambda-s3-setup.md`, `scripts/build_frontend.sh`. **Supersedes:** nothing.

**What happened.** The deployed dashboard loaded, signed in as `admin@avonbrook.example` — the token verified and the tenant resolved — and every panel then said **`Failed to fetch`**: the product summary, the upload, the corpus question. `/api/health` answered `200` through the same distribution at the same moment, so the edge, the API and the database were all fine.

**Cause.** The bundle called `http://localhost:8000`. Three chunks in `frontend/out` contained that string. Next gives **`.env.local` precedence over `.env.production`**, and a developer's `.env.local` carries `NEXT_PUBLIC_API_BASE=http://localhost:8000` for local runs — so the build intended for the distribution baked the workstation's address into the page. Served over `https://<distribution>/`, that is a mixed-content request to the viewer's own machine, which is blocked before it can fail for any reason the browser would explain. "Failed to fetch" is what a blocked or refused `fetch` looks like when there is no response at all.

**Decision.** Deployable builds come from **`scripts/build_frontend.sh`**, which builds with `NEXT_PUBLIC_API_BASE=/` — `lib/api.ts` strips the trailing slash, so the SPA calls `/api/...` on its own origin (D-070 item 5) — and then **fails the build** if `localhost:8000` survives anywhere in `frontend/out`. The same script writes the zip the CloudShell sync consumes, so the packaging step is also no longer hand-made.

**Why the guard rather than documentation alone.** The wrong build is silent: it compiles, passes lint, exports 35 files, deploys, and serves a page that looks completely healthy — the failure only appears in a browser, as a network error with no server-side trace, which is the most expensive kind to debug. A grep after the build costs a millisecond and turns that into a build failure.

**Evidence.** `bash scripts/build_frontend.sh` → `35 files, 392K`, and `grep -rIl "localhost:8000" frontend/out` → nothing; the chunks now contain `"/api/documents"`, `"/api/products"`, `"/api/passport"`. `bash -n` clean. The redeploy of `frontend/out` through the bucket is what a signed-in browser needs to clear the error.

## D-094 — CD is a separate, main-only OIDC workflow; Lambda pins are a lock closure, not a name list

**Date:** 2026-11-29. **Supplements:** §8 and §14 of `specs/v1/lambda-s3-setup.md`. **Supersedes:** the hand-written pin lists in §8's recipe — the extras that section names are now *inputs*, not a list to keep in step by hand.

**Decision 1 — deploy is its own workflow.** `.github/workflows/deploy.yml` is separate from `ci.yml` and `story.yml`, triggered only by `workflow_dispatch`, refusing any ref but `refs/heads/main` with no override, and holding its own concurrency group. A red CI therefore cannot deploy, and neither can a feature branch. Authentication is GitHub OIDC (`id-token: write` assuming `aiforgeiq-github-deploy`), so the repository has exactly one secret and no access key exists to rotate or leak; `scripts/create_github_oidc_role.sh` creates the provider and a role trusted for one repository, one branch and the `sts.amazonaws.com` audience. The workflow re-implements nothing: it calls `scripts/build_frontend.sh`, `scripts/deploy_frontend.sh` and `scripts/build_lambda_packages.sh`, so CI and a workstation cannot drift. After the function update it calls `/api/health` through the distribution and fails the run unless the answer is `200` — a green deploy that leaves `$LATEST` broken is the expensive failure mode.

**Decision 2 — the package pins are computed, not remembered.** Running the §8 recipe as a script exposed three defects in the hand-kept version, each of which fails only at runtime or only on a fresh machine:
1. **`uv export` writes hashes by default**, spreading one requirement across continuation lines. The first attempt copied a single line and every install died with `Trailing \ is not allowed`; `--no-hashes` (plus skipping any residual `\`-terminated line) is now mandatory.
2. **`pymupdf` must not appear in a resolved requirement set.** With it in ingest's list, the resolver pulled `pymupdf-layout`, `pymupdf4llm` and `onnxruntime` (50 MB + 26 MB) and the package hit **262 MB**, over the ceiling; `--no-deps` alone is not enough because PyMuPDF 2.x also ships `pymupdf4llm`/`pymupdf_layout` *inside* the main wheel, so those are stripped as well.
3. **A name list silently loses companion distributions.** `psycopg[binary]` is two distributions and `pyjwt[crypto]` needs `cryptography`; the first closure-bypassing build shipped `psycopg` without `psycopg-binary`, i.e. no libpq in the image and a working `/api/health` that would still fail on the first database call. `scripts/lambda_pins.py` now derives each set from `backend/uv.lock` by following dependency and optional-dependency edges from what the function imports, and the build asserts `psycopg_binary` and `cryptography` are present and that Chroma/ONNX never are.

Also fixed by running it rather than reading it: macOS still ships `python3` 3.9, which has no `tomllib`, so the script selects a 3.11+ interpreter (or honours `PYBIN`) instead of failing with `ModuleNotFoundError`.

**Evidence.** `bash scripts/build_lambda_packages.sh` from the repository root on macOS: `req_api.txt: 53 pinned distributions`, `req_ingest.txt: 41`, `api 186096 KB unzipped (6489 files)`, `ingest 207680 KB unzipped (5257 files)`, exit 0 — both under the 250 MB ceiling and within 3 MB of the packages currently deployed by hand (179.1 MB / 201.2 MB). `bash -n` clean on both scripts; `deploy.yml` parses as YAML. The packages were not invoked on Linux in this session: the workflow's smoke test is what proves a deploy, and `pymupdf`'s AL2023 import remains the one unproven item (`backend/app/parsing/__init__.py` imports it lazily).

## D-095 — The AI provider is switched on in the function's environment, on both functions, not in GitHub

**Date:** 2026-11-29. **Supplements:** §5 of `specs/v1/lambda-s3-setup.md` (whose `OPENROUTER_API_KEY` row said "injected from GitHub Actions secrets at deploy" — corrected in place). **Supersedes:** that row.

**Decision.** The generative provider is configured by environment variables on the Lambda functions, and CD never receives them:

| Variable | Where | Why |
| --- | --- | --- |
| `LLM_PROFILE=openrouter` | both functions | the switch; `off`/absent keeps the degraded path |
| `OPENROUTER_API_KEY` | both functions | only the app needs it; GitHub does not |
| `OPENROUTER_MODEL`, `OPENROUTER_REASONING_ENABLED` | both functions | the measured defaults (D-021) |
| `OPENROUTER_TIMEOUT_SECONDS` | `20` api / `120` ingest | each function's ceiling |
| `WEB_RESEARCH_PROFILE`, `WEB_RESEARCH_PROVIDER`, `NIMBLE_API_KEY` | api only | `/api/research` runs there; ingest never researches |

**Both functions, not one.** `POST /api/ask` runs on `aiforgeiq-api`, but extraction runs inside `aiforgeiq-ingest` — the S3 notification drains the durable queue in that function. A key set only on the API function switches on grounded answers and leaves every upload extracting with the deterministic rule extractor, which looks like "the AI is on" in the Ask box and is invisible in the review queue. That is the failure this entry exists to prevent.

**Why the key is not a GitHub secret.** D-094's workflow replaces code (`update-function-code`) and nothing else, so it has no reason to hold a provider key: a key in GitHub would be a second copy to rotate, readable by every workflow on the branch, for no operational gain. The one thing CI needs is the OIDC role.

**Failure modes are designed, not discovered.** With `LLM_PROFILE=openrouter` and no key, `get_llm_provider` logs a warning and returns `OffLLM` — manual claim entry stays available and nothing pretends to be model-backed. `OPENROUTER_TIMEOUT_SECONDS` is set below each function's own ceiling (20 s inside API Gateway's 29 s, 120 s inside ingest's 900 s) so a slow upstream takes `OpenRouterLLM`'s fallback path — the deterministic excerpt — instead of surfacing as a gateway 504 with no diagnosis. `GET /api/dashboard` reports `provider_status.llm`, so "is the model answering" is a visible fact rather than an inference from logs.

**Addendum — the one class of variable that does belong in GitHub.** `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` are not server secrets: Next inlines them into the export at build time (`frontend/lib/supabase.ts`), so CI must hold them or it builds a site with no sign-in against an API on `TENANCY_MODE=enforced` — a 401 on every call, with nothing on the page to explain it. They are repository *variables* (the publishable key is public by design and RLS protects the data), and `scripts/build_frontend.sh` now takes both, fails the build under `REQUIRE_AUTH=1` when either is missing, and passes them explicitly so a developer's `.env.local` cannot win — the same precedence that baked `localhost:8000` into a deployable bundle (D-093). Everything the server reads stays in the Lambda environment.

**Still open (policy 10).** A real secret store is an owner decision and a new AWS service: SSM Parameter Store `SecureString` (standard parameters carry no charge, but it adds a service and an IAM path) or Secrets Manager (~$0.40/secret/month plus API calls) versus today's Lambda environment variables, which are encrypted at rest by the service's own key and readable by anyone holding `lambda:GetFunctionConfiguration`. Nothing is adopted here; the console value is the pilot's documented position, recorded so it is a choice rather than an omission.

**Consequence for cost and for the corpus.** Extraction becomes model-driven: the measured figure for the six-document AMB-230 corpus was **$0.0166** with reasoning off, and the per-request completion measured at **$0.0016** (D-021 addendum). Uploads during a rehearsal therefore spend credits, and the review queue starts showing model-extracted claims (`extracted`/`needs_review`) instead of rule-extracted ones — approval and publication stay human (policy 7).

## D-096 — The passport page's tests now inspect the file that actually serves /passport/<id>

**Date:** 2026-11-29. **Fixes:** a regression landed by `10e01bc` (D-070). **Supersedes:** nothing.

**What happened.** Both backend CI jobs failed on the pull request — Postgres after 1m42s, SQLite after 2m12s — with the same five tests:

```
FAILED test_p6_frontend_integration.py::test_buyer_passport_route_consumes_only_the_public_projection
FAILED test_p7_buyer_source_line.py::test_buyer_passport_shows_each_source_under_its_value_without_the_toggle
FAILED test_p7_buyer_source_line.py::test_under_review_fields_are_grouped_by_block_card
FAILED test_p7_buyer_source_line.py::test_under_review_card_keeps_acronyms_capitalised
FAILED test_p7_value_scope_integrity.py::test_the_buyer_page_names_a_supplier_typical_value_in_its_own_words
```

Every one of them was a `FileNotFoundError` on `frontend/app/passport/[public_id]/page.tsx`. That file was **deleted on purpose** by `10e01bc`, the static-export change: an export cannot emit a dynamic segment, so the page became `app/passport/page.tsx` reading `?public_id=`, with the CloudFront Function rewriting the published `/passport/<id>` onto it (D-070 item 4). The five content tests were left pointing at the deleted path, so the suite went red at the moment the route moved — and it reports as "missing frontend route", which reads like CI trouble rather than a stale target.

**Decision.** The five tests now read `app/passport/page.tsx`. That is the same contract applied to the file that serves the URL: the page must call only `/api/passport/`, must carry the source line under each value (`fieldSources.length ? <SourceList`), must group under-review fields (`underReviewGroups`, `gap_disclosures`), must print `HS` not `Hs` (`hs: "HS"`), and must name a supplier-typical value in the buyer's own words (`scope === "supplier_typical"`, `Supplier-declared · typical`). Nothing was relaxed: the assertions, the forbidden endpoint list and the no-`verbatim_text` rule are unchanged, and the new target satisfies every one of them — checked string by string before editing.

**Why not restore the dynamic route.** It cannot exist in a static export, and the printed QR target must stay `/passport/<id>` (D-070). Moving the tests to the query-keyed page keeps the check where the behaviour is instead of resurrecting a route the deployment cannot serve.

**Evidence.** From `backend/`: `uv run pytest -q` → **364 passed, 1 skipped** (was 5 failed, 359 passed); `uv run ruff check .` → clean. No application code changed — tests only.

## D-097 — `/investigate` leases its job in the commit that creates it

**Date:** 2026-11-29. **Fixes:** the AT-033 failure that survived D-096 on the SQLite CI job. **Supersedes:** the enqueue-then-claim order inside `POST /api/change-events/{id}/investigate`.

**Symptom.** With the five stale-path tests fixed, Postgres went green and SQLite failed one test:

```
FAILED test_p5_cross_document.py::test_at033_cross_document_newer_source_flips_older_verified_claim
E  AssertionError: {"detail":"an investigation for this change event is already queued or running"}
```

The request had done nothing wrong: it queued the investigation, and something else took it first.

**Cause.** The route called `enqueue_agent` (commits the row `queued`) and then `claim_job` (a second commit flipping it to `running`). `claim_job`'s own docstring says it exists so the synchronous path "must not race the consumer for it" — but two commits leave a window, and the in-process consumer (`JOBS_CONSUMER=true` in the suite) polls every 0.1 s and **also runs `agent` jobs** (`consumer.py:82`). When the consumer won that window, the route's conditional `UPDATE … WHERE state='queued'` matched nothing and it returned `409` — for an investigation that was running perfectly well under another owner. It is a user-visible defect, not a test artifact: pressing "Investigate" could answer 409 at random while a report was already being produced. It surfaced on SQLite because the window is timing-dependent; Postgres and local runs are not immune, they were lucky.

**Decision.** A new `jobs.claim_agent_job` queues **and** leases in a single commit: the row is inserted already `running`, with the request's owner and lease, so no consumer can ever observe it as work to take. A consumer can then only find *abandoned* work, which is exactly what lease recovery is for. The previous semantics are preserved deliberately: an attempt already `running` returns `None` (genuine concurrent request → 409), a row left `queued` by a retryable failure or `recover_expired` **is** leased (that work is waiting for an owner), a `failed` row is re-leased with a fresh budget (a human asking again is new intent), and a `succeeded` row returns `None` (an event with a report is not investigated twice).

**Evidence.** Two new tests in `tests/test_v12_durable_jobs.py` pin the property that removes the race: the row is `running` with `attempts == 1` immediately after the claim, `claim_next` from a **separate session** finds nothing to take, a second claim of the same event returns `None`, and a retry queued by `fail_job` is claimable while a completed run is not. Targeted run: 17 passed. Full suite: see the commit's accompanying run. `uv run ruff check .` clean.

## D-098 — The OIDC `sub` claim carries numeric ids, and Lambda reads the zip as the caller

**Date:** 2026-11-29. **Fixes:** the two reasons the first CD deploy could not run. **Supersedes:** the trust policy and `deploy/` permissions written by `scripts/create_github_oidc_role.sh`.

**Symptom 1 — a perfect trust policy that never matched.** The role existed in `029678959482`, the provider existed with `sts.amazonaws.com` in its client-ID list, the ref guard passed (`ref:refs/heads/main`), and the trust document read exactly as intended — yet every run ended at:

```
Could not assume role with OIDC: Not authorized to perform sts:AssumeRoleWithWebIdentity
```

**Cause.** GitHub now stamps immutable numeric ids into the subject. A temporary probe job printed the token's own claims from a `workflow_dispatch` run:

```json
"iss": "https://token.actions.githubusercontent.com",
"aud": "sts.amazonaws.com",
"sub": "repo:Chuckyecheesy@80786646/AIForgeIQ@1475106649:ref:refs/heads/v1.0-oidc-claims"
```

The subject is `owner@ownerId/repo@repoId`, not `owner/repo`. A `StringEquals` on the name-only form therefore cannot match, and AWS reports it as an authorization denial rather than a mismatch — which is why four earlier runs were spent on the wrong suspects (the provider, the audience, the role ARN, even the possibility of an SCP).

**Fix.** The script writes **both** subjects into one `StringEquals` array — the name form for forward compatibility, the id form because that is what GitHub sends today — and takes `OWNER_ID`/`REPO_ID` to pin the ids exactly; without them it trusts `owner@*/repo@*` for this repository name, which no other owner can hold. The lesson is general: a name-only OIDC trust is a policy that looks right and can never match.

**Symptom 2 — the zip uploaded, then Lambda refused to read it.** With the assume fixed, the frontend job went green and the Lambda job failed inside `update-function-code`:

```
AccessDeniedException … not authorized to perform: s3:GetObject on resource:
"arn:aws:s3:::aiforgeiq-docs-…/deploy/aiforgeiq-api.zip" because no identity-based policy allows the s3:GetObject action
```

**Cause.** `s3:PutObject` was enough for the workflow's own `aws s3 cp`, but `lambda update-function-code --s3-bucket … --s3-key …` validates **the caller's** read access to the object it is told to load. The policy granted only writes, so the upload succeeded and the deployment was denied — with an error that names the zip rather than the missing permission.

**Fix.** The `deploy/*` statement grants `s3:PutObject` **and** `s3:GetObject`. Nothing else widened: the web bucket, the invalidation scope and the two function ARNs are unchanged.

**Evidence.** Run 46274053175: `preconditions: success`, **`frontend → S3 + CloudFront: success`** (the export with the same-origin API base and the inlined Supabase values is live), `packages → Lambda: failure` on the `s3:GetObject` denial above. The claims probe (`v1.0-oidc-claims`) is a temporary branch and gets deleted once the Lambda job is green.

**Outcome.** Run 46274719904 (`Deploy`, `target=all`, ref `main`) is green: `preconditions: success`, `packages → Lambda: success`, `frontend → S3 + CloudFront: success`. Both functions were replaced — `CodeSize` 63,992,925 (api) and 78,714,242 (ingest) — and the job's post-deploy smoke test read `{"status":"ok"}` from `/api/health` on the distribution domain. The `v1.0-oidc-claims` probe branch is deleted; main's `deploy.yml` carries only `guard`, `frontend` and `lambdas`.

## D-099 — The live URL lives in the run summary, not in an `environment`

**Date:** 2026-11-29. **Related:** D-098 (the same `sub` claim, a different suffix).

**Problem.** A green deploy ended with no address a person could click: the run page named no URL, so the site had to be remembered or reconstructed from `DISTRIBUTION_DOMAIN`.

**Option tried and rejected.** A job-level `environment: {name: production, url: https://<domain>/}` makes GitHub render a *View deployment* button, and it does produce the right record — the deployment created in run 46275353359 carries `environment_url = https://d3shv1r8etvbar.cloudfront.net/`. But declaring an environment **rewrites the OIDC subject** to `repo:<owner>@<id>/<repo>@<id>:environment:<name>`, which contains **no ref**, so the trust policy written from D-098 stops matching and the run died at `configure-aws-credentials` with the same `Not authorized to perform sts:AssumeRoleWithWebIdentity` as before. The substitution is silent in the workflow file, which is what makes it a trap: the job reads as "just add a URL".

It also *weakens* the boundary: an environment subject has no ref, so any branch that declares the same environment can request it, whereas `ref:refs/heads/main` cannot.

**Decision.** No `environment:` on the deploy jobs. The three jobs write the site, passport and health URLs into `$GITHUB_STEP_SUMMARY` (and `tee` them to the log so the content is verifiable), which puts clickable links at the top of every run with no AWS trust change and no widening. The button form stays available later as an owner decision: it needs the environment subject added to the trust **and** a deployment branch policy pinning that environment to `main`.

**Evidence.** Run 46275353359 (rejected, environment present) → `##[error]Could not assume role with OIDC`; the correction is verified by the run recorded in this entry's follow-up, where the summary step prints the URLs and the job is green.

## D-100 — The agent loop is a LangGraph `StateGraph`, and a deploy fails unless the new build is serving

**Date:** 2026-11-29. **Implements:** the LangGraph durable-execution direction in `specs/v1/production-architecture.md` §Agent workflows. **Supersedes:** D-045's closing note that "LangGraph remains a V1 wiring detail". **Extends:** `specs/autonomous-change-impact-agent.md`, `specs/architecture.md`, `specs/v1/lambda-s3-setup.md` §14.

**Context 1 — the loop.** `backend/app/agent/graph.py` ran the investigation as a hand-written `while` that was deliberately "LangGraph-shaped" (D-045): the behaviour was right, the framework was absent. The requirement to adopt LangGraph is satisfied without moving any authority: the graph is `plan → act → … → report`, the planner still chooses only read-only tools, `report` is still a node the planner cannot name, and applying the report is still `change_impact.apply_impact_report` outside the package (policy 7, AT-016).

**Decision 1 — the loop is a compiled graph, and its nodes are the old steps.** `langgraph>=1.0` (1.2.24 resolved, with `langchain-core` 1.8.5). `AgentGraphState` carries `trace` with an append reducer, so each iteration returns the entry it added; `act` still commits after every iteration (AT-019); `write_report` is the single write and the fixed final node. The budget is the graph's edge: `plan` routes to `report` when the affordable reads are spent or the planner returns `None`. `build_graph` is exported so the topology can be asserted without running it. The `langgraph.graph` import is function-local: the ingest function imports `backend.app.main` on every cold start and must not pay for a graph it only runs when it drains an agent job.

**Decision 2 — enforced mode cannot boot without a provider.** The live dashboard answered `authentication required` on every operator call while `/api/health` answered `200`; a real Supabase session token (`sub 0d085e6a-…`, `admin@avonbrook.example`) resolved to tenant 1 `manufacturer-admin` against the same database locally, and the `Authorization` header demonstrably reached API Gateway (an oversized bearer header is refused `431`, exactly like a control header). `create_app` now refuses `TENANCY_MODE=enforced` with no `SUPABASE_URL` — the mirror of D-077's provider-with-demo refusal — because that combination can never resolve a principal and only produces 401s behind a green health check.

**Decision 3 — `/api/health` names the build and the auth posture, and the deploy waits for it.** `scripts/build_lambda_packages.sh` stamps `aiforgeiq_build.py` (`BUILD_SHA`, default `git rev-parse HEAD`) into both packages; `/api/health` returns `{status, build, auth: {tenancy, provider}}`; `deploy.yml` polls the distribution until `build == $GITHUB_SHA` (24 × 10 s), then refuses `provider != configured` and an operator route that is not `401` without a token. `update-function-code` returns before warm containers turn over, which is how a deploy reported success while the site was unusable; the run now ends only when the edge serves the build that was published, and fails with the last health body when it does not.

**Cost, measured not assumed.** LangGraph's closure is +50 MB unzipped per function and ingest reached **252,212 KB** — inside the 250 MiB ceiling by under 4 MB. `zstandard` (23 MB, langsmith's trace-compression codec) is pruned in the build, and `langgraph.graph` was first shown to compile and run with it uninstalled; the build asserts the removal and, on Linux, imports the graph. Rebuilt: **api 206,212 KB / 68,786,174 B zipped, ingest 228,896 KB / 83,827,353 B zipped**, about 27 MB of headroom restored, and the workflow uploads through S3 so the 50 MB direct-upload limit does not apply.

**Evidence.** `cd backend && uv run pytest -q` → **370 passed, 1 skipped**; `uv run ruff check .` → clean; `cd frontend && npm run lint && npm run build` → clean. The new `tests/test_p5_langgraph_loop.py` asserts `CompiledStateGraph` with `plan/act/report` and the `plan→act, act→plan, plan→report` edges; `test_v11b_enforced_default.py` pins the new refusal; `test_upload_api.py` pins the health payload; the enforced-mode route table now pairs with a provider URL, as production must. `bash scripts/build_lambda_packages.sh` → both packages under the ceiling with the build stamp.

**Not verified here:** no deployment was run in this session, and the alias-based atomic switch (publish → verify → shift `live`) remains the recommendation rather than an implemented workflow. The convergence gate covers the observable failure without changing AWS resources; the alias would additionally make a rollback a single `update-alias` call.

## D-101 — A stale tab reloads itself, a stale edge fails the deploy, and a release can move an alias

**Date:** 2026-11-29. **Supplements:** D-100 (build identity in `/api/health`). **Extends:** `specs/v1/lambda-s3-setup.md` §14, `frontend/.env.example`, `scripts/create_github_oidc_role.sh`.

**Problem 1 — the page, not the API.** D-100 makes the *API* report which build it is, but the browser is a separately deployed artifact: an open tab keeps the JavaScript it loaded even after the export it came from has been replaced, and Next's content-hashed chunks are deleted with it. The tab then requests chunks that no longer exist, or calls a newer API with older code — indistinguishable, on screen, from the site being broken. The reverse case matters too: CloudFront invalidation is asynchronous, so for a short window after a deploy the URL can still serve the previous HTML.

**Decision 1 — one build id, compared on both sides.** `scripts/build_frontend.sh` now resolves `BUILD_SHA` (default `git rev-parse HEAD`) and does two things with it: inlines it as `NEXT_PUBLIC_BUILD_SHA`, and writes `frontend/out/version.json` (`{"build", "built_at"}`) after the build. `frontend/lib/version.ts` compares the inlined value with `/version.json` (`cache: "no-store"`); `frontend/components/BuildWatcher.tsx` checks on mount, every 60 s and whenever the tab becomes visible, and reloads once per *deployed* build (a `sessionStorage` key stops an invalidation lag from becoming a reload loop). It fails closed: no `version.json`, `next dev`, or an unreadable response means no action. `deploy_frontend.sh` re-uploads `version.json` with `max-age=0,must-revalidate` alongside the HTML and, when `BUILD_SHA` is set, polls the distribution for up to 60 s until the edge reports that build — the deploy fails rather than reporting success for an export the URL never picked up.

**Problem 2 — the release still moves `$LATEST`.** D-100's convergence gate catches a stale build, but a failed release leaves `$LATEST` broken and there is nothing to roll back to. That is the remaining half of "no downtime".

**Decision 2 — publish a version, move an alias, fail before the shift if the build cannot serve.** When the repository variable `API_ALIAS` is set (e.g. `live`), the deploy publishes the updated `$LATEST` as an immutable version and moves the alias to it — one atomic pointer change, no rebuild to roll back. Without the variable it keeps `$LATEST` and the D-100 gate still waits for the new build to answer. `scripts/create_github_oidc_role.sh` gains exactly the permissions that path needs (`PublishVersion`, `GetAlias`, `CreateAlias`, `UpdateAlias`, on the two functions and their `:*` sub-resources) and prints the new variable. The role's trust policy is unchanged.

**One-time steps the owner must take (not performed here), in order.** Repointing the API Gateway integration at the alias is an infrastructure change, not a code change, so it stays in CloudShell — and the permission and the repoint both name an alias that has to exist first:

```
# 1. re-run scripts/create_github_oidc_role.sh (alias permissions on the deploy role)
# 2. set the repository variable API_ALIAS=live
# 3. run one Deploy (target=api): publishes a version and creates the alias
# 4. only now the alias exists:
aws lambda add-permission --function-name aiforgeiq-api --region us-east-2 \
  --qualifier live --statement-id apigw-live --action lambda:InvokeFunction \
  --principal apigateway.amazonaws.com
# 5. API Gateway → the HTTP API → Integrations → the Lambda integration →
#    URI becomes .../functions/arn:aws:lambda:us-east-2:<account>:function:aiforgeiq-api:live/invocations
```

Step 5 is the only one that changes which code serves requests; steps 1–4 leave the `$LATEST` path in charge.

Until that repoint, setting `API_ALIAS` publishes versions and moves an alias nothing calls — harmless, but the build still comes from `$LATEST`, which the convergence gate verifies either way.

**Evidence.** `ZIP=/tmp/frontend-out.zip BUILD_SHA=deadbeefcafe bash scripts/build_frontend.sh` → 36 files, `no localhost API base in the export`, `/version.json` = `{"build": "deadbeefcafe", "built_at": "2026-11-29T15:40:41Z"}`, and `grep -rl deadbeefcafe frontend/out` finds the layout chunk (the inlined id) plus `version.json`; `npm run lint` clean; `next build` clean; `bash -n` clean on the three scripts; `deploy.yml` parses with jobs `guard/frontend/lambdas`.

**Not verified here:** the alias path and the edge-convergence loop were not exercised against AWS in this session — they run on the next `Deploy`. The live URL is currently healthy and the export it serves predates `version.json`, so the watcher is inert until that deploy lands.

## D-102 — A release that fails its own gate moves the alias back, by itself

**Date:** 2026-11-29. **Supplements:** D-100 (convergence and auth gate), D-101 (alias release). **Extends:** `.github/workflows/deploy.yml`, `specs/v1/lambda-s3-setup.md` §14, `AGENTS.md`.

**Problem.** D-101 shrinks a bad release to one `update-alias --function-version <previous>`, but only if someone reads the red run and runs it. The workflow moves `live` immediately after `publish-version` — that is, *before* the convergence and auth gates run — so a build that fails either gate is already the version a repointed API Gateway serves. "A rollback exists" is not "a bad release cannot stay live", and the person who has to act is often not watching.

**Decision.** The publish step records what a rollback would restore *before* anything moves (`ALIAS_PREV_VERSION`, `none` when this run is creating the alias) and sets `ALIAS_MOVED=1` only once the alias actually moved. The gate step writes `GATE_PASSED=1` as its last action, so that marker exists only when both the convergence check and the auth check passed. A final step with `if: failure()` then restores `ALIAS_PREV_VERSION` when the shift happened and the gate did not pass, polls `/api/health` until the edge stops reporting the failed commit, and writes a "Rolled back" block into the run summary.

Three properties are deliberate:

- **It cannot undo a good release.** A failure after `GATE_PASSED=1` (the summary step, a subsequent step) leaves the alias where it is.
- **It does not guess.** When this run created the alias there is no earlier version; the step refuses to delete the alias — that would break an integration that already targets it — and prints the exact `update-alias` to run instead.
- **The run stays red.** The rollback repairs what is serving; it does not convert a failed release into a passing one, so the failure is still investigated.

**Evidence.** `.github/workflows/deploy.yml` parses (`yaml.safe_load`); every `run:` block in the `lambdas` job passes `bash -n`; the rollback step was executed against a stubbed `aws`/`curl` in four cases: no shift → no AWS call; gate passed → no AWS call; gate failed with a known previous version → `update-alias --name live --function-version 6`, `Rolled back` in the summary; gate failed on a just-created alias → no AWS call, remediation printed.

**Not verified here.** The failure branch has not run against AWS — that would mean shipping a deliberately broken build to production. Its first real firing is the evidence to append above.

## D-103 — The passport shell resolves its id from the path too, and never idles on a loading state

**Date:** 2026-11-29. **Fixes:** every QR/printed-passport URL `/passport/<public_id>` rendering "Loading the published passport…" forever. **Relates to:** D-070 item 4, `specs/frontend-specification.md` (`/passport`).

**Problem.** The CloudFront Function is a *viewer-request* rewrite: it changes the request sent to S3, and the browser's own URL keeps `/passport/<id>` with no query string. The shell resolved the id only through `useSearchParams()`, which reads the browser's URL, so it found none — and the load effect's `if (!publicId) return;` left `loading` at `true`, so a scanned code sat on the loading screen indefinitely. The e2e suite visits `/passport?public_id=…` directly, which is why it stayed green while a real phone could not read a passport.

Reproduced on `https://d3shv1r8etvbar.cloudfront.net/passport/not-a-real-public-id`: `location.pathname` `/passport/not-a-real-public-id`, `location.search` `""`, page text `Loading the published passport…` after 8 s, and no `/api/passport` request in the network log.

**Decision.** `publicIdFromLocation(queryId)` prefers `?public_id=`, then the address bar's own query (so a first client effect that runs before `useSearchParams` catches up cannot call the id missing), then the last path segment of `/passport/<id>` (rejecting the export's own `index.html`). With no id resolvable the page shows its existing "not published, or was never issued" message instead of spinning: a bare shell is a broken link, and the loading state must never outlive a request that will not be made. QR codes and printed passports need no re-issue — they already encode the path form that now works.

**Evidence.** The export (`NEXT_PUBLIC_API_BASE=/`, no `localhost:8000` in `out/`) served by a throwaway static server applying the same rewrite rules as `scripts/cloudfront_passport_rewrite.js`, with `/api/*` proxied to the distribution so the browser stays same-origin:

| URL | Result |
| --- | --- |
| `/passport/not-a-real-public-id` | fetch `GET /api/passport/not-a-real-public-id` (404) → "This passport link is not published, or was never issued." — previously: loading, forever |
| `/passport/?public_id=not-a-real-public-id` | same message (unchanged) |
| `/passport/` | same message — previously: loading, forever |

`npm run lint` clean; `npm run build` clean (Next 15.5.29, 8 static pages).

**Automated coverage.** The path form is now a test, not a manual step. The Playwright suite's origin is a test-only reverse proxy (`frontend/e2e/support/passport-rewrite-proxy.mjs`) that applies the function's passport rule to the origin request and forwards everything else — so `page.goto("/passport/<id>")` is a real document load, the address bar keeps the path form, and the page must resolve its id from it. `passport.spec.ts` asserts both directions: a scanned code renders the published passport (heading, manufacturer, its own QR image), and an unknown path id reports "not published" instead of waiting. Mocking the document with `page.route()` was tried first and rejected: Chrome classifies a synthesized response as a public address space, so the page's fetch to the loopback API is refused before it is sent — the harness has to rewrite the request, as the edge does. `next dev` moved to `:3105` behind the proxy on `:3100`, which keeps the backend's CORS allow-list (built from `PUBLIC_BASE_URL`) naming one origin. Full suite: 13 passed, 1 skipped (`npx playwright test`).

**Not verified here.** The live distribution still serves the pre-fix bundle, so a real-phone scan remains broken until the next `Deploy`; the fix and its test run against a local origin applying the same rewrite, not through CloudFront itself, and the proxy deliberately does not emulate the function's directory-index rule (`next dev` serves those routes itself).

## D-104 — Every claim and every conflict says which passport block it belongs to

**Date:** 2026-11-29. **Fixes:** the operator could read `/evidence` as a flat list of field keys — `manufacturer`, `product_identifier`, `alloy` — with no way to tell which part of the passport a value feeds, and the conflicts panel identified a competitor by its field key alone. **Relates to:** `specs/frontend-specification.md` (`/evidence`), D-039.

**Problem.** The claim list was already grouped by block, but the group heading is a scroll context, not a property of the claim: once a row was selected, or a claim was read in the detail pane or the conflicts panel, the block was nowhere on screen. `product_identifier` and `manufacturer` sat next to each other with unrelated-looking names and no shared label, and a conflict showed a value and an id with no statement of what part it belonged to.

**Decision.** The block label is carried by the claim itself, not only by its position in the list. Each claim row prints a block chip next to its field key (`Identity`, `Materials`, `Origin & manufacturing`, `Sustainability`, `Internal — never public` for a calculation input), the claim detail and research-claim cards already printed the same chip, and each conflict card prints it beside the competing field — so the winner and the loser in a conflict are identified by the same label. The chip's `title` states what it means, and the section copy names the four blocks and the internal one. Grouping stays: the chip answers "what is this?", the heading answers "where am I?".

**Evidence.** `npm run lint` clean; `npx tsc --noEmit` clean; `npm run build` clean (Next 15.5.29, 8 static pages). The labelling is now a test, not a screenshot: `e2e/evidence.spec.ts` reads `field_blocks` from `GET /api/products/1`, then checks the chip on **every** rendered claim row and **every** conflict card against that mapping (and pins the seeded `net_mass_kg` conflict to `Materials`) — so a row that loses its label, or a chip that drifts from the server's mapping, fails the suite. `npx playwright test e2e/evidence.spec.ts` → 4 passed (15.1 s).

**Not verified here.** The deployed distribution still serves the pre-change bundle until the next `Deploy`; the Playwright run exercises `next dev` against the seeded corpus, not the CloudFront build.

## D-105 — A passage is judged as evidence for the claim, not for "the value"

**Date:** 2026-11-29. **Fixes:** the `/evidence` passage row read `Supports the value` / `Contradicts it` / `Does not support it`, and the verdict badge printed the raw enum (`SUPPORTS`) beside `rulegrader`. **Relates to:** `specs/frontend-specification.md` (`/evidence`), `backend/app/providers/judge.py`.

**Problem.** Three labels in one row used two referents — "the value", then "it" twice — and neither named what the RuleGrader actually answers. `RuleGrader.assess_support(question, unit_text, candidate_value)` scores one cited passage against this claim, and the passage an operator finds with **Search evidence** and cites is that claim's own support evidence; the verdict is support *for the claim*. "Supports the value" invited the other reading — that the page had validated the value itself — which judging a passage never does: it does not verify the claim, and the claim still needs the human **Approve**.

**Decision.** One referent, the claim. The buttons read **Supports the claim / Contradicts the claim / Doesn't support the claim**; the badge reads `supports claim | contradicts claim | doesn't support claim` (styles unchanged, `assessed_by` still beside it, so a `rulegrader` verdict is distinguishable from a human one); and one line under the row states the question — does the passage cited for this claim support the claim — explicitly not a verdict on whether the claim is true. The search box's placeholder names the same intent (`search for the passage that supports this claim`). No behaviour changed: same endpoint, same three assessments, same reason requirement for the last two, same status transitions, and judging a passage still never verifies a claim.

**Evidence.** `npm run lint` clean; `npm run build` clean (Next 15.5.29, 8 static pages); `npx playwright test e2e/evidence.spec.ts` → **4 passed** (28.7 s). The wording is a test, not a screenshot: that suite now asserts the `Judge this passage:` row and all three button labels on a real claim's cited passage, so the row cannot drift back to a value-referent unnoticed.

**Not verified here.** The deployed distribution still serves the pre-D-105 bundle until the next `Deploy`; the rendering was checked in the Playwright suite (`next dev` + seeded corpus), not on the CloudFront build.

## D-106 — The citation picker offers the line that matched, ranked, not a page of context

**Date:** 2026-11-29. **Fixes:** `GET /api/evidence` (`q` filter, `snippet`, ordering) and the `/evidence` claim-editor picker. **Refines** D-051 — the picker still reads the product's stored corpus and still does not call Standard RAG; the question is "which passage did I read?", not "what does retrieval rank?".

**Problem.** Reported from the live `/evidence` screen: "the RAG output is too long and includes too many non-relevant information for citing part." Measured on the deployed app with `q=ER4043`: **7 candidates, and the best one was last**. The ordering was `Evidence.id.desc()` — newest row first — so the spreadsheet cell that literally *is* the value (`#43`, `ER4043`, 6 characters) came after three near-identical spec-sheet page units (`#538/#537/#536`, same excerpt), an engineering drawing whose excerpt opened in its tolerance boilerplate (`#535`), a BOM line, and a French data sheet. Two defects: the excerpt was a fixed 160-character window centred on the literal query string (`…arel, Québec) Fasteners: … Filler: ER4043 …` started mid-word and spent half its length on unrelated text), and nothing ranked the matches, so page-sized units buried the exact cell; the three identical rows were the same paragraph from three versions of one document.

**Decision.** Three deterministic changes, no model and no new endpoint fields:

1. **The excerpt is the passage's own line or sentence** (`_passage_excerpt`): a contiguous slice of the stored text, cut at the nearest sentence terminator or newline around the hit (a `.` inside `1.0` is not a terminator), trimmed to 160 characters at whitespace boundaries only when that sentence is longer than the preview, `…` where it continues. Ten lines of a page no longer arrive because one sentence matched; nothing is reworded, so provenance still holds.
2. **Candidates are ranked by how strongly they cite** (`_match_order`): the unit that *is* the value, then a unit opening with it, then a short line containing it, then a page or drawing that merely mentions it; shorter first inside a tier, newest id as the last tie-break. A query ranks a bounded window (5×limit, capped at 200 rows); no query means browsing, and newest-first stays the order.
3. **One passage is offered once per document**: the same sentence from another version of the same document collapses into the newest, so three versions of a spec sheet are one choice, not three.

**Evidence.** Same corpus, same query, after the change: `#43 ER4043` → `#377 TIG rod ER4043 (consumable)` → `#536 …4 × M6x16 A2 stainless screws (supplied loose) Filler: ER4043 Finish: Bare, brushed Mass: 1.42 kg…` → `#535 …TIG WELD, FILLER ER4043;…` → the two French sheets. `cd backend && uv run pytest ../tests` → **375 passed, 1 skipped** (5 new in `tests/test_evidence_picker_api.py`: the excerpt is the matching sentence, never opens or closes mid-word, a cell's excerpt is the cell, the value cell outranks the page, and no document repeats a sentence); `uv run ruff check .` → clean; `cd frontend && npm run lint` → clean; `NEXT_PUBLIC_API_BASE=/ npm run build` → clean (8 static pages). The claim-editor picker also shows locator chips (sheet/row/cell, page) per candidate, which the manual-claim picker already did.

**Not verified here.** Not deployed: the CloudFront build still serves the pre-D-106 bundle, and the picker's rendering was not exercised in a browser after the change — the API semantics are covered by the tests above, the UI change is additive text.
