# Spec — Requirements

## DPP field set (V0; completeness denominator = 25 fields in 4 blocks)

| Block | Field key | Notes / known corpus evidence |
| --- | --- | --- |
| Identity | `product_name` | "TIG-welded aluminium sensor bracket" (spec sheet) |
| Identity | `product_identifier` | Avonbrook P/N AMB-230; customer P/N LH-SB-0230 |
| Identity | `manufacturer` | Legal name + full site address (Avonbrook Precision Works (Example) Inc., 77 Millrace Industrial Road, Stratford, ON N5A 9Z9) |
| Identity | `product_description` | Free-text summary |
| Identity | `drawing_revision` | AMB-230-D01 Rev A |
| Materials | `main_materials` | 6061-T6 angle 50×50×6 + 6061-T651 plate 6 mm |
| Materials | `alloy` | 6061-T6 / 6061-T651 |
| Materials | `composition` | typical % by mass (fiche: Si 0.62, Fe 0.31, … Al balance) |
| Materials | `filler_metal` | ER4043 |
| Materials | `other_materials` | 4 × M6×16 A2 stainless screws |
| Materials | `net_mass_kg` | 1.42 verified (conflict with draft 1.24) |
| Origin | `country_of_manufacture` | Canada |
| Origin | `manufacturing_site` | Stratford, Ontario |
| Origin | `material_supplier` | Alumarel inc. (Saint-Hyacinthe, QC) |
| Origin | `supplier_site` | Saint-Hyacinthe, Québec |
| Origin | `country_of_metal_cast` | **gap/lot-dependent** — lot 25-0187: Canada (Québec); lot 26-0611: UAE |
| Origin | `hs_code` | 7616.99 "suggested" (**weak evidence** — informal notes) |
| Origin | `manufacturing_process` | routing (TIG weld, machining) |
| Sustainability | `recycled_content` | typical 30% vs **lot-level** (25-0187: 30%; 26-0611: 0%) — applicability hotspot |
| Sustainability | `carbon_footprint_per_kg` | typical 2.1 vs lot 26-0611: 8.6 kg CO2e/kg |
| Sustainability | `carbon_footprint_per_part` | `[TBD]` in draft (gap) |
| Sustainability | `substances_of_concern` | `[TBD]` in draft (gap) |
| Sustainability | `end_of_life_recyclability` | nothing on file (gap) |
| Sustainability | `repairability_disassembly` | nothing on file (gap) |
| Sustainability | `quality_certifications` | Avonbrook ISO 9001 in progress; Alumarel valid |

L&H 12-point buyer request maps 1:1 onto these fields (see `docs/documentation-audit.md` mapping table).

## Claim statuses (brief §8)

`extracted → needs_review → verified | rejected`. Transitions:
- `verified` only ever by **human approval** via POST approve. Never by LLM/agent.
- `needs_review` entered automatically: conflicts detected, weak/insufficient evidence, `[TBD]`, applicability mismatch, operator edit, change-event impact (deterministic flip).
- `rejected` by human, with reason; retained in history.
- Editing a stored value sets `edited_by_operator=true`, moves the claim to `needs_review`, keeps original extracted value + evidence + prior decisions in history.

## Requirements (functional)

R1 Upload PDF/XLSX/webpage/plain-text → immutable `document_versions` (sha256; bytes on disk, outside DB). Same-bytes re-upload → "already ingested", no new version.
R2 Same logical document detected → offer new version (human confirms); creates `change_events` on confirm.
R3 Classify every document (`doc_type`, relevance); irrelevant → parked with reason; PII/internal docs blocked by manifest allow-list **before** indexing.
R4 Extract candidate claims per doc type with Pydantic structured output; every claim carries `evidence_scope` (product_level | supplier_lot | supplier_typical | unknown) and evidence links with page/sheet/row/cell provenance. French input → English value + original French text verbatim in the evidence unit.
R5 `[TBD]`/blank/"to confirm" → **gap signals**, never claim values.
R6 Validation pass: cross-claim conflicts (e.g. 1.24 vs 1.42 kg), gaps, applicability (supplier % ≠ product %).
R7 Retrieval (Standard RAG) works with **zero remote providers** (BM25 + vector + RRF fusion + standard rerank; no remote call at any stage).
R8 Review Center: approve/reject/edit per claim; manual claim entry (degraded-mode path); conflict resolution = approve one + reject others with reason; history preserved.
R9 Publish gate: all 4 blocks have ≥1 verified claim → publish action (human) → immutable passport version; `public_id` stable; QR serves latest published snapshot.
R10 Public passport = **allow-listed projection of verified claims only**; needs-review/dropped claims auto-removed on change; internal docs/reports never public.
R11 Change Impact Agent (brief §7): ≤6 iterations, 6 read-only tools, structured evidence-cited impact report; deterministic service flips affected claims to needs_review; agent cannot approve/publish.
R12 Deleted-provider parity: every UI action must work with `LLM_PROFILE=off` (manual entry → approve → publish).
R13 Unparseable docs (image scans): stored + listed, `ingest_status=unparseable`, not indexed, no claims. Bytes that are not text (NULs, undecodable control data) are parked as `relevance=unsupported` with the reason instead of failing during evidence insert.
R14 Multi-tab workbooks: index per-sheet with sheet provenance; extraction product-scoped (AMB-230 tabs only yield AMB-230 claims).
R15 No remote retrieval/judging dependency: ingestion, chunking, embeddings, BM25, vector retrieval, answer generation and context assembly construct no remote client (`Reranker=StandardReranker`, `judge=RuleGrader`). The app must run with no remote provider configured (test-asserted).
R16 Minimal grounded-answer endpoint **`POST /api/ask`** (shape in `specs/api-specification.md`): question → Standard RAG retrieval (hybrid + RRF + standard rerank) → token-budget ContextSelector → LLM answer with evidence citations; internal operator endpoint only (never in the public passport URL space); `LLM_PROFILE=off` → search-parity payload (`answer=null, result="provider_off"`, evidence = retrieval results); **cut-first under time pressure** — the vertical slice and the passport flow never depend on it.
R17 **Evidence reconciliation (D-026):** whenever a new claim arrives for a product+field that already has claims, a deterministic classifier compares it against existing active claims (skipping multi-valued fields and `supplier_lot` rows) and persists a `reconciliation_assessments` row ∈ `new | correction | typo | duplicate | superseding | contradiction | insufficient`. Equal-reliability formal documents with no date difference are a contradiction, not a supersession; a newer/higher-reliability source only *proposes* a value. Old claims/documents are never deleted; the LLM supplies only the explanation string, never the class or state change.
R18 **Deterministic calculation engine (D-026):** `backend/app/calculations.py` computes `carbon_footprint_per_part` (passport-visible, replaces the `[TBD]` gap), `material_purchase_cost` and `sourcing_by_country_pct` (internal-only), and `composition` normalization, purely from verified claim values (no network, no LLM arithmetic). A recompute inserts a new `calculations` row and stamps the prior approved row `superseded`; the passport reads only `approved` rows. All-verified inputs auto-approve; a composition not summing to 100 is stored `conflict` for human review.
R19 **Calculation inputs are claims:** internal `material_*` field keys are entered via the manual-entry path with an evidence link to the real invoice/workbook unit; they keep provenance, are never in the 25-field denominator, and never appear in the public projection.
R20 **5-action human approval (D-026):** `accept | override | reject | request_evidence | defer`, each writing an append-only `approval_records` audit row (activity, actor, human_name, decision, previous/proposed/final value, reason, evidence_ids, calculation_ids, claim_id). `request_evidence` and `defer` leave the claim `needs_review` (never verified). The actor guard rejects agent/llm actors on claim and calculation approval (403).
R21 **Passport disclosure classes (D-026):** the public payload carries `disclosure_classes` per field ∈ `verified | supplier-declared | estimated | unknown` and an "estimated (calculated)" disclosure; internal cost/sourcing never public.
R22 **Cross-document change events (D-048):** a change event may be opened when **two different documents** state different values for one product + `field_key` and one of them is deterministically newer — not only when a document is revised. Deterministic code (never the LLM/agent) orders the sources — `doc_creation_date` → `doc_received_date` → `uploaded_at`, then document-type reliability, else **no ordering** — and persists `kind ∈ revision|cross_document` plus `recency {basis, newer_version_id, older_version_id}` on `change_events`. A `cross_document` event opens automatically in the ingestion validation pass only when the disagreement affects a **verified** claim; otherwise it opens on explicit human request (`POST /api/change-events`, agent/llm actor → 403). Its two versions must belong to different `document_id`s. Investigation, report schema and flip are the revision path's: read-only agent, one evidence-cited report spanning both documents, deterministic flip of the older verified claim to `needs_review`, human re-decision. The newer value is never auto-verified, `recency.basis="none"` forbids a supersession recommendation, and no document/version/claim/evidence row is deleted or merged. `supplier_lot` rows never trigger one (different batches, not competing statements). **Adoption path (D-048 addendum):** going with the newer value is `approve` on the newer document's own claim plus `reject` of the superseded one (or one `POST /api/claim-conflicts/{id}/resolve` call) — never `override` on the older claim, which keeps that claim's source version; the event is `resolved` only after every affected claim is decided again, and with `recency.basis="none"` there is no flip target, `apply` flips nothing, and the only closure is the human acknowledgement `POST /api/change-events/{id}/resolve` with a required reason (`resolution.outcome="contradiction_acknowledged"`), which needs no `claim_conflicts` row.

## Acceptance tests → test mapping (brief §11; automated, synthetic fixtures unless noted)

| AT | Requirement | Automated test (synthetic fixtures; AT-001–032 use the 35%→20% story, AT-033/034 a two-document disagreement) |
| --- | --- | --- |
| AT-001 | Upload + extract supported attributes | `test_at001_extract_spec_sheet_attributes` (fixture product spec PDF) |
| AT-002 | Declaration v1 value linked to source passage | `test_at002_v1_claims_have_evidence` (fixture declaration v1, 35%) |
| AT-003 | Evidence provenance (doc/version/page) | `test_at003_provenance_chain` |
| AT-004 | Unsupported → insufficient evidence | `test_at004_insufficient_evidence` |
| AT-005 | Genuine conflict detected | `test_at005_conflict_on_mass` (fixture conflict pair) |
| AT-006 | Approve → verified | `test_at006_approve_flips_status` |
| AT-007 | Upload v2 → revision detected | `test_at007_v2_version_detection` (20%) |
| AT-008 | Changed value 35%→20% identified | `test_at008_agent_identifies_change` |
| AT-009 | Dependent v1 claim found | `test_at009_dependent_claim_found` |
| AT-010 | Evidence-backed impact report (old+new) | `test_at010_impact_report_cites_evidence_ids` |
| AT-011 | Uncertainty: supplier data ≠ finished-product composition | `test_at011_applicability_uncertainty` |
| AT-012 | Affected claim out of public output while under review | `test_at012_public_projection_drops_needs_review` |
| AT-013 | Passport updated only after human approval | `test_at013_publish_creates_v1_snapshot_with_only_verified_fields` |
| AT-014 | QR opens current public passport | `test_at014_qr_png_encodes_the_public_passport_url` + manual scan in rehearsal |
| AT-015 | Public endpoints expose no internal docs/reports | `test_at015_public_isolation` (+ PII-marker scan) |
| AT-016 | Agent cannot approve/publish | `test_agent_actor_cannot_approve_a_claim`, `test_agent_actor_cannot_publish_a_passport` (`tests/test_at016_agent_privileges.py`) |
| AT-017 | V1 tenant isolation — **met 2026-11-29**: two real Supabase sessions driven by `scripts/at017_probe.py` (26 PASS · 0 FAIL · 1 SKIP) across products, claims, evidence units, retrieval, documents, object keys, passport versions and change events, plus the reviewer's publish refusal; `specs/v1/production-architecture.md` §V1.1 gate evidence |
| AT-018–019 | V1 (private S3 storage; retry/idempotency) | AT-019 evidenced in `specs/v1/production-architecture.md` §V1.2 (`tests/test_v12_durable_jobs.py`, `tests/test_v12_agent_durability.py`); AT-018 open with V1.0 |
| AT-020 | Correction/superseding proposed, previous preserved | `test_at020_correction_superseding_proposes_new_value_keeps_previous` |
| AT-021 | Contradiction flagged, no silent overwrite | `test_at021_contradiction_flagged_for_review_no_silent_overwrite` |
| AT-022 | Typo detected on transposed digits | `test_at022_typo_detected_on_transposed_digits` |
| AT-023 | Duplicate matches existing value | `test_at023_duplicate_matches_existing_value` |
| AT-024 | Insufficient evidence classified | `test_at024_insufficient_evidence_classified` |
| AT-025 | `carbon_footprint_per_part` deterministic | `test_at025_carbon_footprint_per_part_is_deterministic` |
| AT-026 | `material_purchase_cost` + currency normalization | `test_at026_material_purchase_cost_normalizes_currency` |
| AT-027 | `sourcing_by_country_pct` by value | `test_at027_sourcing_by_country_percentage_by_value` |
| AT-028 | Recalc supersedes old; provisional until verified | `test_at028_recalc_supersedes_old_and_marks_provisional` |
| AT-029 | Composition conflict flagged, not chosen | `test_at029_composition_conflict_flagged_not_chosen` |
| AT-030 | All 5 actions write a full audit record | `test_at030_all_five_actions_write_full_audit_record` |
| AT-031 | Agent/llm cannot approve calc or claim (403) | `test_at031_agent_cannot_approve_calculation_or_claim` |
| AT-032 | Passport shows calculated carbon; internal cost hidden | `test_at032_passport_shows_calculated_carbon_and_hides_internal_cost` |
| AT-033 | Cross-document: a deterministically newer document's claim flips the older **verified** claim to `needs_review`; the newer value is not auto-verified; both evidence chains cited; approving the newer document's own claim + rejecting the superseded one resolves the event, and the republished field cites the **newer** document (no `override`, no merge, no row deleted) | `test_at033_cross_document_newer_source_flips_older_verified_claim` |
| AT-034 | Cross-document with no determinable recency is a contradiction, not a supersession: no replace recommendation, report carries `unresolved_questions`, `apply` flips nothing (`[]`), and the event closes through the human acknowledgement route with a **required reason** even though **no `claim_conflicts` row exists**, leaving the verified claim untouched | `test_at034_cross_document_no_ordering_is_a_contradiction` |

Additional non-AT automated suites: parsers, versioning immutability, RRF fusion, Standard RAG reranker (`test_standard_reranker_deterministic`), fusion-vs-rerank separation (`test_fusion_vs_rerank_separation`), no-network-when-providers-disabled (`test_no_provider_client_when_disabled`), token-budget context selection (`test_context_token_budget`), grounded-ask citations (`test_ask_grounded_citations`, `test_ask_provider_off`), RuleGrader semantics, completeness formula, lifecycle guards, publish-section isolation, degraded-mode end-to-end (R12), privacy allow-list assertion. Build timeline, per-phase checkpoint gates, and the concrete pass criteria (commands of record, determinism policy, rehearsal) are defined in `specs/testing-and-acceptance.md`.

## Out of scope (V0)

No auth/accounts/roles (URL space separation only), no multi-tenant, no ERP/EDI ingest, no AWS, no CUSMA/regulatory determinations, no OCR, no file formats beyond PDF/XLSX/webpage(+optional plaintext), no autonomous approval/publication. V1: listed in `specs/v1/production-architecture.md` only.
