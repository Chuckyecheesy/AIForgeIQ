# Plan — Evidence Reconciliation & Deterministic Calculation Engine (V0)

## Goal

Add an evidence-driven reconciliation workflow and a fully deterministic calculation
engine to AIForgeIQ **in V0 before the Sun 2026-11-29 12:00 cutoff**, without breaking
approved decisions (AGENTS.md #9, D-005 25-field denominator, D-006 cut order, D-010
Standard RAG default, human-only approval/publication).

## Decisions locked in the interview

1. **Scope:** full workflow in V0 (not V1). Smallest reliable slice; tiered cut order below.
2. **Calc inputs:** extend the demo allow-list (D-024) with real cost docs already in
   `Avonbrook/` — Valdora `Factura_VAL-A-2291.pdf`, Bayline `BAY-33019.pdf`, Jorvantek
   `JVT-CI-26014.pdf`, Quillmont `QIS-INV-57731.pdf`, `AMB_Series_Costing_2026.xlsx`.
3. **Calc outputs vs denominator:** only `carbon_footprint_per_part` becomes a
   passport-visible calculated field (replaces the `[TBD]` gap). `material_purchase_cost`
   and `sourcing_by_country_pct` are **internal-only** (operator UI + audit, never public).
   The 25-field denominator and public allow-list are unchanged (D-005 preserved).
4. **Approval:** new append-only `approval_records` table; 5 actions
   (accept / override / reject / request_evidence / defer). Existing
   `claim_status_history` still appended. `approved_by` = actor label (agent/llm → 403);
   `human_name` = free-text operator name.
5. **Reconciliation:** new append-only `reconciliation_assessments` table with the
   7-value taxonomy. `claim_conflicts` stays for the scalar approve-one/reject-others flow.
6. **Calc cut order (new work), on top of D-006:** must-have = deterministic engine,
   `carbon_footprint_per_part`, `material_purchase_cost`, `sourcing_by_country_pct`,
   material composition calc, currency/unit conversion, recalc-on-approve, calc audit
   history, 5-action approval, full reconciliation taxonomy. Cut-first = advanced
   environmental calcs beyond per-part carbon → advanced composition normalization →
   nonessential calc UI polish. **Do not cut** purchase cost or sourcing-% by value.

## Constraints preserved

- No Backboard dependency. WebRouter unchanged (web research/retrieval adapter only).
- Standard RAG default; RAG-Jev optional; no `TYPESAFE_API_KEY`; Jev never initialized when disabled.
- Deterministic code owns approvals, status transitions, calculations, versioning, publication. LLM/agent recommends only.
- No autonomous publishing; human presses publish.
- Privacy traps never ingested/public; seed allow-list enforced + tested.

## Data model changes (`specs/database-schema.md`)

New tables (all append-only where noted):

- **calculations**: `id` PK · `product_id` FK · `formula_key` · `formula_version` ·
  `input_claim_ids` JSON · `output_value` JSON · `output_unit` · `currency` ·
  `conversion_rate` · `status` ∈ `provisional|approved|conflict|superseded` ·
  `approved_by` · `approved_at` · `created_at` · `supersedes_id` nullable.
  Insert-only; a recompute inserts a new row and stamps the old one `superseded`.
- **calculation_inputs**: `id` PK · `calculation_id` FK · `claim_id` FK ·
  `input_value` JSON · `unit` · `currency` · `conversion_rate` · `created_at`.
  One row per input; makes every calc reproducible from source claim IDs.
- **reconciliation_assessments**: `id` PK · `product_id` FK · `field_key` ·
  `new_claim_id` FK · `existing_claim_ids` JSON · `classification` ∈
  `new|correction|typo|duplicate|superseding|contradiction|insufficient` ·
  `ai_explanation` · `evidence_ids` JSON · `created_at` · `resolved_approval_id` nullable.
- **approval_records**: `id` PK · `product_id` FK · `activity` · `actor` ·
  `human_name` · `decision` ∈ `accept|override|reject|request_evidence|defer` ·
  `previous_value` JSON · `proposed_value` JSON · `final_value` JSON ·
  `reason` · `evidence_ids` JSON · `calculation_ids` JSON · `claim_id` FK nullable ·
  `reconciliation_assessment_id` FK nullable · `at`.

Column additions:

- **claims**: `currency` (nullable), `country` (nullable), `verification_status`
  (mirror of `status` for the spec's "verification status" field).
- **document_versions**: `original_filename`, `doc_creation_date`, `doc_received_date`.
- **evidence**: already has `url` locator; no change (source URL covered).

Invariants to add: `calculations`/`calculation_inputs`/`reconciliation_assessments`/
`approval_records` are insert-only (no UPDATE/DELETE path); a `verified` claim's value
changes only via approval endpoints; a calculation is `approved` only from verified inputs
+ passing validation (or explicit human accept).

## Calculation engine (`backend/app/calculations.py`, new)

Pure deterministic functions; no network, no LLM arithmetic. Base currency = **CAD**.

- `carbon_footprint_per_part` (`cfp-v1`) = `carbon_footprint_per_kg` × `net_mass_kg`
  → kg CO2e/part. Passport-visible when approved.
- `material_purchase_cost` (`mpc-v1`) = Σ(`material_quantity` × `unit_price`) over
  material purchase line items, each normalized to CAD via stored `conversion_rate`.
  Internal-only.
- `sourcing_by_country_pct` (`sbc-v1`) = per country:
  Σ(purchase_value of lines whose `country_of_metal_cast`/`country` = country) ÷
  Σ(total material purchase_value) × 100. Internal-only.
- `composition` (`comp-norm-v1`, cut-first advanced) = normalize fractions to sum 100;
  validate; flag if inputs sum ≠ 100 ± tolerance.

Rules:

1. Inputs are **verified claim IDs only** for an `approved` result. Any `needs_review`
   input ⇒ `provisional`. Conflicting inputs (two verified values for one input slot) ⇒
   `conflict` + flag for human review; never silently pick one.
2. Recalc trigger: `review.py` approve/override paths call `recalculate_product(product_id)`
   after a claim value changes. New `calculations` row inserted; old stamped `superseded`;
   `calculation_inputs` snapshot the values used.
3. "Latest approved" ≠ "latest": passport reads only `status=approved` calc rows.
4. Calculation approval: deterministic auto-`approved` when all inputs verified + validation
   passes (`approved_by="system:deterministic"`); otherwise `provisional`/`conflict` and a
   human `accept` (via approval workflow) is required. Agent/LLM actor rejected 403.

## Reconciliation engine (`backend/app/reconciliation.py`, new)

Runs in the ingestion validation pass (after `detect_conflicts`) whenever a new claim
arrives for a product+field that already has claims:

1. Pair new claim vs each existing claim for the same `field_key` (skip multi-valued set
   per D-014 and `supplier_lot` rows per claim-lifecycle).
2. Deterministic classifier assigns one of the 7 values using: document dates
   (`doc_creation_date`/`doc_received_date`), source reliability, doc type, explicit
   supersede language, value equality, and `evidence_scope`. The **AI explanation string
   is generated by the LLM when available (`LLM_PROFILE!=off`), else a deterministic
   template**; the classification + state change is always deterministic.
3. Persist `reconciliation_assessments`; when classification ∈
   {contradiction, correction, superseding, typo} also create/extend `claim_conflicts`
   and move affected claims to `needs_review` (append-only history). Never delete old
   claims/documents. Never auto-approve; the newer value is only *proposed*.

## 5-action approval (`backend/app/review.py` + routes)

- `accept` → approve proposed claim (existing approve) + accept provisional calc.
- `override` → edit to a manual value then verify in one act (records previous/proposed/final).
- `reject` → reject with required reason.
- `request_evidence` → claim stays `needs_review`, set `needs_evidence` flag, audit row.
- `defer` → claim stays `needs_review`, audit row with reason, no status change.
- Every action writes an `approval_records` row with all required fields + related
  `calculation_ids`. Actor guard: agent/llm/model/ai/bot → 403 (extend D-017 guard).

## API additions (`specs/api-specification.md`)

- `POST /api/claims/{id}/request-evidence`, `POST /api/claims/{id}/defer`,
  `POST /api/claims/{id}/override` (accept/reject/edit unchanged).
- `GET /api/reconciliation-assessments?product_id=`, `GET /api/reconciliation-assessments/{id}`.
- `GET /api/calculations?product_id=`, `GET /api/calculations/{id}`,
  `POST /api/calculations/{id}/approve`.
- `GET /api/approval-records?product_id=`.
- Passport payload: add calculated `carbon_footprint_per_part` with a
  `"estimated (calculated)"` disclosure; add disclosure classes
  `verified | supplier-declared | estimated | unknown`. Internal cost/sourcing never public.

## Spec / doc updates

- `specs/requirements.md`: add R17–R21 (reconciliation, calc engine, 5-action approval,
  calc audit, passport calculated field + disclosure classes); add AT-020…AT-032 map.
- `specs/claim-lifecycle.md`: 5-action semantics, calc approval, disclosure classes.
- `specs/database-schema.md`: new tables + columns + invariants above.
- `specs/api-specification.md`: new endpoints + passport payload.
- `specs/autonomous-change-impact-agent.md`: agent may *read* reconciliation/calc state
  via existing read-only tools; still cannot approve/publish/calc-approve.
- `specs/document-ingestion.md`: validation pass calls reconciliation; cost-doc parsing.
- `specs/frontend-specification.md`: Reconciliation panel + Calculation panel in
  `/evidence`; internal cost/sourcing in operator UI only; passport disclosure chips.
- `specs/testing-and-acceptance.md`: AT-020…AT-032 + phase gate.
- `specs/overview.md`: add a Cost & Sourcing beat + a Calculation beat to the demo.
- `docs/decisions-log.md`: append D-025 (this feature; supersedes D-024 demo list).
- `seed/demo-corpus-manifest.md` + D-024: add the 5 cost docs to the allow-list.
- `README.md`: one-line feature mention; env unchanged.

## Ordered tasks (checkpoint-gated)

1. **Docs first (no code):** update all specs + decisions-log D-025 + manifest + README.
   Gate: specs consistent; D-005/D-006/D-010/AGENTS #9 intact.
2. **Schema + migrations:** add 4 tables + claim/document_version columns; update
   `backend/app/models`. Gate: `uv run pytest` green (existing 130) + new model tests.
3. **Calculation engine:** `calculations.py` + `recalculate_product` + calc-approve
   endpoint + actor guard. Gate: AT-025/026/027/028/029/031 green; `ruff` clean.
4. **Reconciliation engine:** `reconciliation.py` + wire into validation + endpoints.
   Gate: AT-020/021/022/023/024 green.
5. **5-action approval:** request-evidence/defer/override + `approval_records` + audit.
   Gate: AT-030 green; existing approve/reject/edit still green.
6. **Passport + disclosures:** calculated field + disclosure classes + public isolation.
   Gate: AT-032 green; AT-015 still green (no internal cost/sourcing public).
7. **Demo corpus + beat sheet:** add 5 cost docs; update `scripts/verify_real_corpus.py`
   gate + `docs/demo-runbook.md`. Gate: real-corpus gate PASS; demo runs twice.
8. **Frontend:** Reconciliation + Calculation panels (operator only). Gate:
   `npm run lint && npm run build`; degraded-mode path clickable.
9. **Final:** full `uv run pytest`, `ruff`, frontend lint/build, `scripts/demo.sh` twice,
   degraded-mode (`LLM_PROFILE=off`, `JEV_*` unset) end-to-end.

## Acceptance tests (new)

AT-020 correction/superseding proposed, previous preserved · AT-021 contradiction flagged,
no silent overwrite · AT-022 typo (1.24 vs 1.42) · AT-023 duplicate · AT-024 insufficient ·
AT-025 `carbon_footprint_per_part` deterministic · AT-026 `material_purchase_cost` +
currency normalization · AT-027 `sourcing_by_country_pct` by value · AT-028 recalc on
approved change, old calc superseded, provisional until verified · AT-029 calc conflict
flagged not chosen · AT-030 all 5 actions write full audit row · AT-031 agent/llm cannot
approve calc/reconciliation (403) · AT-032 passport shows calculated value with
"estimated" disclosure, internal cost/sourcing never public.

## Risks & mitigations

- **17h window:** tiered cut order; core (cost + carbon + sourcing% + approval +
  reconciliation) is must-have; advanced env/composition/UI polish cut-first.
- **Real-corpus cost parsing:** invoices are PDFs; reuse PyMuPDF page extraction +
  label-window scanner (D-014/D-015). If a cost PDF is an image scan → `unparseable`,
  exclude from calc inputs (no fabricated values).
- **Denominator/gate stability:** calculated field attaches to existing
  `carbon_footprint_per_part`; 25-field denominator unchanged.
- **Determinism:** all arithmetic in `calculations.py`; LLM only writes explanation text;
  tests run offline with `LLM_PROFILE=mock`/`off`, `JEV_*` unset.

## Validation commands (commands of record)

- `cd backend && uv run pytest` (all green incl. AT-020…032)
- `cd backend && uv run ruff check .` (clean)
- `uv run --project backend python scripts/verify_real_corpus.py` (GATE: PASS)
- `cd frontend && npm run lint && npm run build`
- `scripts/demo.sh` twice consecutively; degraded-mode run with `JEV_*` unset.

## Out of scope

V1 AWS, multi-tenant, auth, OCR, autonomous publish/approve, Backboard, new public DPP
fields, changing the 25-field denominator, LLM arithmetic.