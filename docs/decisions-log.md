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

**Decision:** RAG-Jev is a Retrieval-Augmented Generation (RAG) architecture that uses **Jev** — a non-generative "System One" classification model from TypeSafe AI — to filter, rerank, and gate retrieved context before an LLM generates an answer. Jev evaluates inputs against defined questions in parallel and returns calibrated probabilities across typed judgment formats — **Choice, Score, and Noul** — to cut latency and cost vs. full LLMs for intermediate pipeline decisions.
The retrieval subsystem is always written **RAG-Jev**; the classification model alone is **Jev**. Never "JEV RAG"/"Jev-RAG"/"jev-rag" in AIForgeIQ-authored docs and code identifiers where avoidable.
**Candidate pool (V0):** rank-bm25 + sentence-transformers all-MiniLM-L6-v2 (local CPU) in a persistent Chroma collection (metadata filtering), fused with RRF.
**Rationale / constraints:** Jev sits behind a provider-like JSI with env-configured endpoint/key. **The actual API/auth/response schema must be verified against official TypeSafe AI docs before implementing — do NOT fabricate the endpoint or response format.** Never assume Jev is on OpenRouter. OpenRouter is the separate generative provider (structured DPP claim extraction, agent reasoning).
**Date:** 2026-11-27 (planning, owner-confirmed). **Supersedes:** brief's "JEV RAG" phrasing (naming only; semantics unchanged).

## D-004 — Provider fallback & degraded mode ladder

**Decision:** 
- `JevProvider` JSI: `JEV_PROFILE=jev` (remote, docs-verified) | `JEV_PROFILE=rule` (deterministic RuleGrader implementing the same interface and calibrated-probability-compatible semantics). RuleGrader ships first.
- `LLMProvider` JSI: `LLM_PROFILE=openrouter` | `mock` (deterministic, for tests/rehearsal) | `off`.
- Degraded ladder: Jev off → rule grading; OpenRouter off → skip auto-extraction (manual claim entry path); both off → ingestion + local search + evidence inspection + manual verify/publish still work. The demo must survive every profile combo.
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

**Decision** (user-directed refactor, user-confirmed 2026-11-28): **Standard RAG** (BM25+vector hybrid, RRF k=60, deterministic score-based StandardReranker, token-budget deterministic ContextSelector, optional `/api/ask` grounded answers) is the primary system. Jev becomes an **optional relevance-scoring/context-selection enhancement** behind the `JevProvider`/`Reranker` JSIs, never initialized when disabled (`JEV_PROFILE=rule` or unset ⇒ no Jev client, no remote call; `Reranker=StandardReranker`, `judge=RuleGrader`). The app runs completely without Jev, the TypeSafe SDK, and any `TYPESAFE_*` key — **no `TYPESAFE_API_KEY` variable exists or will be introduced**; `JEV_API_URL`/`JEV_API_KEY` are the only Jev-specific config. Naming: the default subsystem is **"Standard RAG"**; **"RAG-Jev" names only the optional Jev-enhanced configuration**; "Jev" is the model. Under `JEV_PROFILE=jev`, one lazily-initialized client provides both `judge` and rerank scores; missing keys/unverified contract ⇒ warn, fall back to `rule`, surface active profiles in `GET /api/dashboard` `provider_status`.
**Supersedes in part:** D-003 (definition/naming rule retained for the *enhancement mode*; the "gate must not be cut" mandatory-gate framing is superseded) and amends D-004's ladder order (unset-`JEV_*` becomes the rehearsed default bottom rung).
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
6. **Degradation:** `JEV_PROFILE=jev` still falls back to `RuleGrader` with a warning because the TypeSafe AI contract is unverified (AGENTS.md); no Jev client is constructed. Relevance classification is keyword-based over extracted text; empty-text documents stay `relevant` so the parser's `unparseable` path still owns scans.
**Rationale:** Zero-network determinism for CI (R7/R12/R15), provenance integrity (AT-002/003), no fabricated provider contracts, and privacy traps provably absent from the index.
**Date:** 2026-11-28. **Supersedes:** none (implements plan Phase 3 within D-004/D-010 constraints).

## D-013 — Phase 3 ingestion: deterministic extraction, source-unit evidence linking, provider degradation

**Decision:** The P3 ingestion graph is deterministic code around a thin provider seam:
1. **Extraction profiles:** `LLM_PROFILE=mock` (default) uses a deterministic rule-based extractor (`backend/app/ingestion/extraction.py`) over `Label: value` lines (PDF page / plaintext / webpage units) and spreadsheet label/value cell pairs (column A label, column B value, sheet-scoped to the product's part number). `off` skips auto-extraction (manual entry path). `LLM_PROFILE=openrouter` is **not wired in P3**: it logs a warning and degrades to `off` rather than emitting stub "model" claims — OpenRouter structured extraction remains an open task.
2. **Evidence linking is source-unit only:** each claim links the immutable evidence unit it was extracted from, graded by `RuleGrader.assess_support` (supports / contradicts / insufficient). Retrieval-based cross-unit corroboration is deferred to the Change Impact agent's read-only tools (P5); it keeps at most one source document version per claim's provenance (AT-002/AT-003) and avoids pulling unrelated units into a claim's provenance.
3. **Gaps:** `[TBD]`/blank/"to confirm"-style placeholders become **gap signals** — a claim row with `value = null`, `extraction_meta.is_gap = true`, status `needs_review` — never a claim value.
4. **Validation:** competing scalar values for one field create an unresolved `claim_conflicts` row and move the competing claims to `needs_review` (append-only `claim_status_history`). Ingestion never produces a `verified` claim.
5. **Privacy gate:** title/filename markers block before parsing; internal-text markers block after parsing. Blocked bytes are discarded, the document is recorded `privacy_blocked`/`parked` so the operator sees it arrived, and nothing is indexed or claimed.
6. **Degradation:** `JEV_PROFILE=jev` still falls back to `RuleGrader` with a warning because the TypeSafe AI contract is unverified (AGENTS.md); no Jev client is constructed. Relevance classification is keyword-based over extracted text; empty-text documents stay `relevant` so the parser's `unparseable` path still owns scans.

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
2. **Repeatable gate:** `scripts/verify_real_corpus.py` runs the six real Avonbrook AMB-230 documents through upload → process → claims on a throwaway DB with `LLM_PROFILE=mock` and the `JEV_*` family unset, printing PASS/FAIL per gate item and exiting non-zero on failure. It asserts: all versions `complete`; every non-gap claim traces to its verbatim evidence (raw value, numeric match, or value tokens — covers French `2,1` and draft `0.3`→30 %); exactly one `net_mass_kg` conflict (1.24 vs 1.42) with all competing claims `needs_review`; no auto-verified claims; both `[TBD]` gaps; accented French provenance with `supplier_typical` scope; and AMB-230 product scoping of the overview.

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

**Checks that produced the correction (rehearsed on throwaway DBs, `LLM_PROFILE=mock`, `JEV_*` unset):** all seven upload `201` and reach `complete`; 33 claims; two open conflicts (`net_mass_kg` 1.24 vs 1.42, and `country_of_metal_cast` — the second only appears because CU-25-0187 is in the demo list, not the six-document gate); gaps `carbon_footprint_per_part`, `substances_of_concern`; four block approvals give 16 % completeness and open the gate; publish returns v1; the public projection, disclosures and `qr.png` (802 bytes, `image/png`) serve as specified.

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

**Evidence (real corpus, throwaway DB, `LLM_PROFILE=mock`, `JEV_*` unset):** the revised fiche yields `recycled_content` `0` / `carbon_footprint_per_kg` `8.6` for lot `26-0611` (and 30/2.1 for `26-0204`, 35/1.9 for `26-0877`), all scope `supplier_lot`; no `26` value anywhere; no `recycled_content` conflict; 33 claims before the revision, 42 after. The report states `recycled_content` 30 (supplier_typical) → 0 (supplier_lot) and carbon 2.1 → 8.6, raises the applicability question as unresolved, and names the two verified claims as affected. `apply_impact_report` flips `[22, 24]`, the preview lists both fields under `would_leave`, and the publish gate then refuses with `publish gate: block Sustainability has no verified claim`. Approving the lot 26-0611 0 % claim resolves the change event and republication v2 serves `recycled_content: 0` with `status_disclosures: ["supplier-lot value"]` behind the same `public_id`.

**Demo consequence (runbook updated):** the change beat now needs one operator approval between the flip and the republish — the block is empty by design. `docs/demo-runbook.md` §7.3/§7.4/§8 are rewritten around what the platform now produces, and the "lot table not extracted" gap is removed from §11.

**Result (2026-11-28):** `cd backend && uv run pytest ../tests` → **150 passed** (4 new tests in `tests/test_lot_table_extraction.py`); `uv run ruff check .` → clean; `scripts/verify_real_corpus.py` → **GATE: PASS** (31 claims, unchanged); rehearsal → **PASS**.
**Date:** 2026-11-28. **Supersedes:** the "Known gap carried forward" paragraph in D-024 and runbook §11 item 3.
