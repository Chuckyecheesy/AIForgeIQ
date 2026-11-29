# Spec — Database Schema (SQLite / SQLAlchemy 2.x)

V0 uses a simplified subset of the brief §9 baseline. SQLite file at `DATABASE_PATH` (default `data/db.sqlite`). Uploaded file bytes live on disk under `UPLOAD_DIR` — never in the DB.

V1.1b adds one optional target: when `DATABASE_URL` is set the same schema runs on Postgres (Supabase, D-066/D-071). The tables below stay dialect-portable, Alembic remains the only migration mechanism (D-056), and the SQLite default is unchanged so V0 keeps running with no account or remote provider (policy 3).

## Tables

### manufacturers
`id` PK · `name` UNIQUE · `legal_address` · `created_at`. V0: single row — Avonbrook Precision Works (Example) Inc.

### users (stub, superseded)
`id` PK · `manufacturer_id` FK → manufacturers · `name` · `role` · `created_at`. No auth in V0; the operator is implicit. Never used for authorization decisions, and superseded by `memberships` in V1.1b — no code reads it.

### memberships (V1.1b, D-068)
`id` PK · `user_subject` UNIQUE (the provider's `sub` claim — opaque, not an email) · `manufacturer_id` FK → manufacturers · `role` ∈ `manufacturer-admin|reviewer|read-only` (CHECK) · `email` (display only, nullable) · `created_at`.
One row per authenticated user: the **source of truth for tenant and role**. The token identifies, this row authorizes — a token's own `role` claim is the provider's (`authenticated`) and is never read as an application role. No FK to `auth.users`: that table is Postgres-only and the suite runs on SQLite; a stale row for a deleted user is refused by token verification before it is read. `AUTOINCREMENT`/serial `id` is dialect-portable through SQLAlchemy.

### products
`id` PK · `manufacturer_id` FK · `part_number` UNIQUE (AMB-230) · `customer_part_number` (LH-SB-0230) · `name` · `public_id` (unguessable, created for demo convenience) · `created_at`.

### documents (logical identity)
`id` PK · `product_id` FK (nullable for noise docs) · `title` · `doc_type` (classifier) · `counterparty` · `relevance` (relevant | noise | privacy_blocked) · `parked_reason` · `language` (ISO-639; `fr`/`en`) · `created_at`.
Version matching key: normalized(`title`) + `doc_type` + `counterparty` — see `specs/document-ingestion.md`.

### document_versions (immutable)
`id` PK · `document_id` FK · `manufacturer_id` FK (nullable; denormalized tenant) · `version_no` (starts 1) · `sha256` · `storage_key` (relative path under UPLOAD_DIR, tenant-prefixed `{manufacturer_id}/…` since D-076) · `mime_type` · `page_count` · `uploaded_at` · `ingest_status` ∈ `queued|parsing|extracting|linking|complete|failed|unparseable|parked` · `ingest_error` · `process_run_id`.
**Uniqueness is per tenant (D-075):** `UNIQUE (manufacturer_id, sha256)`, not `sha256` alone. Two manufacturers may hold identical bytes (the same supplier certificate), while one may not hold the same bytes twice. The tenant is copied onto the row because a unique constraint sees only its own row; the upload and research paths set it from the owning product. An unowned document (V0 demo noise) has a NULL tenant and sits outside the constraint, which only the unscoped demo principal can create.
**Immutability:** rows are insert-only. Re-parse overwrites nothing; new version inserts a new row. No UPDATE/DELETE on this table (enforced by service code + tested).

### evidence (immutable extraction units)
`id` PK · `document_version_id` FK · `locator_type` ∈ `page|sheet|row|cell|url|line` · `locator` JSON (`{"page":1}`, `{"sheet":"AMB-230","row":14,"col":"C"}`, …) · `char_start`, `char_end` (offsets within extracted text) · `text` (verbatim passage — French kept verbatim) · `text_en` (translation/normalization, nullable) · `unit_hash` (sha256 of canonical locator+text). Insert-only.

### claims
`id` PK · `product_id` FK · `field_key` (see `specs/requirements.md`) · `value` (JSON: typed value or gap payload) · `unit` · `evidence_scope` ∈ `product_level|supplier_lot|supplier_typical|unknown` · `status` ∈ `extracted|needs_review|verified|rejected` · `origin` ∈ `llm|manual` · `edited_by_operator` bool · `extraction_meta` JSON (confidence, model, prompt rev) · `source_document_version_id` FK (manual claims: version entered against, nullable if user-only) · `created_at` · `updated_at`.
Multiple competing claims per `field_key` persist; the conflict is data (see `claim_conflicts`), not an error.

### claim_evidence
`id` PK · `claim_id` FK · `evidence_id` FK · `assessment` ∈ `supports|contradicts|insufficient` · `assessed_by` ∈ `rulegrader|llm|operator` · `assessment_meta` JSON (probabilities/scores) · `created_at`.

### claim_conflicts
`id` PK · `product_id` FK · `field_key` · `claim_ids` JSON (≥2) · `detected_at` · `resolved_at` nullable · `resolution` JSON (`{"approved_claim_id":…, "rejected_claim_ids":[…], "operator_reason":"…"}`). Competing claims stay in history; resolution records human decision.

### change_events
`id` PK · `document_id` FK (the document whose version is under investigation — the revised document for `revision`, the deterministically newer document for `cross_document`) · `kind` ∈ `revision|cross_document` (default `revision`; D-048) · `field_key` nullable (the disagreed field of a `cross_document` event; `null` for a revision, which may change several fields) · `old_version_id` FK · `new_version_id` FK · `recency` JSON · `detected_at` · `status` ∈ `pending_confirmation|investigating|report_ready|resolved` · `agent_run_id` FK nullable · `impact_report` JSON (schema in `specs/autonomous-change-impact-agent.md`) · `affected_claim_ids` JSON (deterministic output of applying the report) · `resolved_at` · `resolution` JSON nullable (how the event closed: `{outcome, basis, reason, actor}` for a `basis="none"` acknowledgement; `null` when it closed because the affected claims were decided).

- `revision`: `old_version_id` and `new_version_id` are two versions of the **same** `document_id`; only a human-confirmed version pairing creates the row; `recency` is `null`.
- `cross_document` (D-048): the two versions belong to **different** `document_id`s. `recency` = `{basis ∈ document_date|received_date|upload_date|reliability|none, newer_version_id, older_version_id}` and is written by deterministic code before investigation; `newer_version_id` is `null` when `basis="none"`. `old_version_id` is the version whose verified claim is displaced; `new_version_id` is the deterministically newer version, whichever was ingested first.

Neither kind merges documents or rewrites versions/claims. Investigation is agent work; the `verified→needs_review` flip is a **deterministic service**, recorded with timestamps.

### passport_versions (immutable snapshots)
`id` PK · `product_id` FK · `public_id` (unguessable token; **stable across rows for the same product**) · `version_no` · `payload` JSON (allow-listed projection of `verified` claims at publish time; block/field/status; completeness %; source summary incl. doc names/types/pages; gap disclosures) · `published_at` · `published_by` (operator marker in V0).
Publish action inserts a row; latest row for `public_id` is what the public endpoint serves. Uniqueness: (product_id, version_no); standard index on (public_id, published_at DESC).

### agent_runs (investigation trace)
`id` PK · `change_event_id` FK · `created_at` · `finished_at` · `iterations_used` · `trace` JSON (per-iteration tool name, input, output) · `llm_profile` in effect · `outcome` ∈ `report_ready|budget_exhausted|interrupted` · `error` nullable. The trace is checkpointed after every iteration, so a run a worker restart cut short (`interrupted`) keeps what it observed instead of reading as empty (D-058).

### calculations (D-026, insert-only)
`id` PK · `product_id` FK · `formula_key` · `formula_version` · `input_claim_ids` JSON · `output_value` JSON · `output_unit` · `currency` · `conversion_rate` · `status` ∈ `provisional|approved|conflict|superseded` · `approved_by` · `approved_at` · `created_at` · `supersedes_id` FK nullable. A recompute inserts a new row and stamps the prior approved row `superseded`; the passport reads only `approved` rows.

### calculation_inputs (D-026, insert-only)
`id` PK · `calculation_id` FK · `claim_id` FK nullable · `input_value` JSON · `unit` · `currency` · `conversion_rate` · `created_at`. One row per input; makes every calculation reproducible from source claim ids.

### reconciliation_assessments (D-026, insert-only)
`id` PK · `product_id` FK · `field_key` · `new_claim_id` FK · `existing_claim_ids` JSON · `classification` ∈ `new|correction|typo|duplicate|superseding|contradiction|insufficient` · `ai_explanation` · `evidence_ids` JSON · `created_at` · `resolved_approval_id` FK nullable · `change_event_id` FK nullable (set when this assessment opened a `cross_document` change event — the disagreement affected a verified claim; D-048).

### approval_records (D-026, append-only)
`id` PK · `product_id` FK · `activity` · `actor` · `human_name` · `decision` ∈ `accept|override|reject|request_evidence|defer` (plus `edit` for the legacy edit path) · `previous_value` JSON · `proposed_value` JSON · `final_value` JSON · `reason` · `evidence_ids` JSON · `calculation_ids` JSON · `claim_id` FK nullable · `reconciliation_assessment_id` FK nullable · `at`.

### research_runs (D-027, append-only)
`id` PK · `product_id` FK nullable · `query` · `topic` ∈ `origin|tariff|environmental|dpp|other` · `profile` (`off|webrouter`) · `provider` (who answered, or `off`) · `requested_provider` (`auto` or the pinned slug; equal to `provider` when the pin held) · `status` ∈ `running|ok|no_results|provider_off|provider_error` · `result_count` · `created_documents` · `document_version_ids` JSON (the `document_versions` acquired or reused) · `error` nullable · `created_at`.
One row per external research run. It records what was asked and what came back; acquired pages themselves live in `documents` (`doc_type="web_research"`), `document_versions` and `evidence` (`locator_type="web"`), so they keep the same immutable provenance as the corpus. A run never writes a claim (`specs/web-research.md`).

### processing_jobs (V1.2 durable queue)
`id` PK · `kind` (the unit of work; `ingest` today) · `target_id` (what the work acts on — a `document_versions.id` for `ingest`) · `idempotency_key` unique (`ingest:version:{id}`, so a repeated request reuses the job instead of starting a second run) · `state` ∈ `queued|running|succeeded|failed` · `attempts` · `max_attempts` (default 3) · `lease_owner` · `lease_expires_at` (a worker's claim expires, so an abandoned job is reclaimed rather than lost) · `last_error` · `created_at` · `started_at` · `finished_at`.
One row per unit of background work. The row is the durable record; the in-request thread that V0 started is gone. A claim is a conditional update on `id` and the expected state, so two workers cannot both win, and an expired lease returns the row to `queued` while `attempts < max_attempts`. A job never approves, verifies or publishes: it runs ingestion and writes the same rows the pipeline always wrote.

### Migrations
Schema changes are versioned with Alembic under `backend/migrations/`, resolved from `DATABASE_PATH` the same way the app resolves it. `0001_processing_jobs` added the durable queue; `0002_baseline_v0_schema` is the frozen baseline of the V0 schema, guarded per table so a pre-Alembic database records history without rebuilding. From empty, `upgrade head` builds the whole schema and `alembic check` is clean. Startup **checks** the schema and never creates or alters it; applying revisions is an explicit step (`uv run alembic upgrade head`) before the app starts, run by `scripts/dev.sh`, `scripts/demo.sh` and the test fixtures (D-056, D-059).

### Column additions (D-026)
- `claims`: `currency`, `country`, `verification_status` (mirror of `status`).
- `document_versions`: `original_filename`, `doc_creation_date`, `doc_received_date`.

## Invariants (test-enforced)

1. `document_versions`, `evidence`, `passport_versions` are insert-only (no mutation/deletion paths exist anywhere).
2. A `verified` claim's set only changes via human-review endpoints (approve/reject/edit rows are appended; status transitions recorded).
3. Change-event flips produce a `claim_status_history` entry (append-only table: `claim_id, from_status, to_status, reason: {code, change_event_id?, operator?}, at`) — history is never overwritten.
4. Public passport payload is buildable purely from `passport_versions.payload`; the public API never queries claims/documents directly.
5. `sha256(PDF/XLSX)` uniqueness: identical bytes never create a second `document_versions` row (asserted on upload).
6. `calculations`, `calculation_inputs`, `reconciliation_assessments`, `approval_records` are insert-only (no UPDATE/DELETE path except the deterministic `superseded`/`approved` status stamp on `calculations`); a calculation is `approved` only from verified inputs + passing validation, or explicit human accept.
7. `research_runs` is append-only apart from the run's own terminal status stamp; acquired research evidence is written as ordinary immutable `documents`/`document_versions`/`evidence` rows and never as claims (D-027).
8. `processing_jobs` rows move only `queued → running → succeeded|failed`; a worker claims by conditional update, an expired lease is reclaimable, and `idempotency_key` is unique so a retried request cannot create a second job for the same target.
9. A `change_events` row is internally consistent with its `kind` (D-048): `revision` ⇒ both version ids resolve to one `document_id` and `recency` is null; `cross_document` ⇒ the two version ids resolve to **different** `document_id`s, `recency` is present, and `document_id` equals the version id that `recency.newer_version_id` names (or `new_version_id` when no ordering exists).
