# AGENTS.md — Engineering Rules for AI Coding Agents (AIForgeIQ)

Read this file completely before making any change. Then read `specs/v1/production-architecture.md` for the V1 direction, and the V0 specification that covers the area you are about to touch (`specs/requirements.md`, `specs/architecture.md`, `specs/database-schema.md`, `specs/claim-lifecycle.md`, `specs/rag-pipeline.md`, `specs/api-specification.md`, `specs/frontend-specification.md`, `specs/testing-and-acceptance.md`). Approved specifications are the source of truth.

## Where the project stands (2026-11-29)

**V0 is done and frozen.** The build the hackathon delivered is on `main` (`17f8a7a`): a local-first, single-operator digital product passport — ingest → evidence units → claims → human review → publish → public passport with QR. AT-001…AT-016 are automated and green; `scripts/demo.sh` passed twice consecutively and once with `LLM_PROFILE=off`; the rehearsed snapshot and the open pre-event items are recorded in `specs/testing-and-acceptance.md` §4.

**V1 is the active workstream.** New capability, new integrations, and every spec change that widens scope belong to V1. V0 takes only defect, security, and regression fixes, and each one must leave the V0 acceptance suite green — never weaken, skip, or re-scope a V0 acceptance to fit a V1 change.

## Policies (from the project brief §14 — binding, verbatim)

1. Read root AGENTS.md and relevant specifications before making changes.
2. Treat approved specifications as the source of truth; record conflicts and ask before consequential changes.
3. Keep V0 local-first. Do not implement V1 AWS infrastructure during the hackathon unless explicitly requested.
4. Keep V1 requirements documented separately from V0 implementation tasks.
5. Use provider, storage, and database boundaries that permit migration without excessive abstraction.
6. Preserve evidence provenance end-to-end; never invent claims or evidence.
7. Deterministic code owns approvals, authorization, status transitions, versioning, completeness, and publication. The LLM/agent never performs any of these.
8. Add tests with each feature; report actual test commands and results.
9. Prioritize one complete end-to-end vertical slice over disconnected feature breadth.
10. Do not add AWS services beyond Lambda and S3 without documenting the need, alternatives, cost/complexity implications, and obtaining owner approval.

**Policy 3 note (owner, 2026-11-29):** the hackathon window closed with V0 shipped, so the "unless explicitly requested" condition is now satisfied — V1 infrastructure work is in scope. V0 itself stays local-first and must keep running with no AWS account, no remote provider, and local SQLite/Chroma.

## Additional hard rules from the owner

- **No autonomous publishing.** A human approves claims and presses publish; the public passport updates only through that human action (AT-013/016). Accounts, roles, and durable jobs in V1 do not move publication into an agent or an automatic process.
- **Tenant isolation is a server-side property.** Never derive the tenant from a request body, header, path id, or any other client-supplied value; resolve it from the authenticated session and scope every query, retrieval call, and object key by it (AT-017).
- **Roles are enforced on the server.** `manufacturer-admin` / `reviewer` / `read-only` are checked per route, on every mutating call. Hiding a control in the UI is not a control.
- **No AWS service beyond Lambda and S3 without the documented need, alternatives, cost/complexity estimate, and owner approval** (policy 10). The open decisions in `specs/v1/production-architecture.md` — API Gateway, the frontend hosting pattern, managed Postgres hosting and connection pooling, the auth provider, and the secret mechanism — belong to the owner. Propose them with evidence; never adopt one because it is convenient.
- **Never ingest or publicly expose privacy-trap files** (`99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, internal ISO memos with PII). The demo corpus is defined by the seed manifest allow-list; tests assert this. In V1 the same allow-list and privacy assertions must hold per tenant, not only for the demo corpus.
- **Verified PDF facts are facts; planning-time inferences are not.** `docs/documentation-audit.md` records which is which. The same discipline applies to V1: a candidate service, limit, or cost is a proposal until it is measured or documented.
- **Jev is removed from the product (D-042).** There is no Jev/TypeSafe client, no `JEV_*` variable and no `TYPESAFE_API_KEY`; support assessment is the deterministic, network-free RuleGrader. V1.3's persistent tenant-scoped retrieval is still Standard RAG — do not reintroduce a remote judge or a model-enhanced retrieval mode without owner approval.
- **No durable state in a Lambda filesystem.** Uploaded documents, job state, and published artifacts live outside ephemeral storage; "it works locally" is not evidence that it works on Lambda.
- **Secrets stay out of the repository and the client bundle.** `.env` is gitignored, `.env.example` carries names only, and the V1 secret store is an owner decision.

## V1 scope, order, and gates

Source of truth: `specs/v1/production-architecture.md` (capabilities AT-017, AT-018, AT-019). Work the roadmap in order and finish a working slice inside a phase before opening the next. A phase is done only when its gate is demonstrated with actual commands, real output, and the matching spec update.

The order and scope are the spec's **proposed roadmap, not a first-release promise**: security, data isolation, reliable storage, and recoverable workflows come before feature breadth, and no phase is skipped on the way to a demo. The gates below restate the spec's capabilities as evidence to produce — they add no requirement the spec does not already state, and where a gate and the spec disagree the spec wins and this table is corrected.

| Phase | Scope | Gate (done = every item shown with real output) |
| --- | --- | --- |
| V1.0 Foundation | cloud deploy design; Lambda packaging for FastAPI; S3 private storage; database selection; environments/secrets | the app serves the V0 vertical slice (upload → process → review → publish → public passport) against private S3 and the chosen database; no local filesystem carries state; secrets come from the chosen store; **AT-018**: private buckets, encryption, access policies, authorized upload/download, file validation, and retention/deletion policies |
| V1.1 Multi-manufacturer | authn, roles, tenant isolation, audit (**met 2026-11-29** — V1.1a principal seam and every operator family scoped: products/claims/evidence/documents, retrieval and change events, calculations, reconciliation, research, dashboard, roles enforced server-side, per-tenant BM25 indexes, D-060/D-061/D-062; the identity provider is decided — Supabase Auth, D-068 — and V1.1b's identity slice has landed (D-072: `memberships` + revision, JWKS-backed bearer resolver behind the seam, `DATABASE_URL`/`MIGRATION_DATABASE_URL` with SQLite still the default); the Postgres path now migrates and serves on the real project (D-073: baseline FK ordering fixed, `TEST_POSTGRES_URL` opt-in harness, V0 slice + V1.1b suites green on Postgres); version hashes are tenant-scoped (D-075), object keys are tenant-prefixed (D-076), vectors live in per-tenant collections and a configured provider now refuses the demo principal (D-077); frontend sign-in is built and exercised against the live project (D-078: client-side Supabase session, bearer on every call, product from the dashboard), and AT-017 is demonstrated with three real sessions through `scripts/at017_probe.py` — 26 PASS · 0 FAIL · 1 SKIP, `specs/v1/production-architecture.md` §V1.1 gate evidence) | AT-017: a second tenant cannot reach another tenant's documents, claims, evidence, change events, passport versions, retrieval results, or objects — including by guessing ids; roles enforced server-side |
| V1.2 Reliable AI workflows | persistent jobs for ingestion **and** agent investigations (**landed** — `processing_jobs`, idempotent enqueue, leases, bounded retries, per-iteration trace checkpoints, interrupted runs retained, `backend.app.worker`; D-057/D-058) | AT-019: processing and agent runs survive a worker restart; a retried request cannot create a duplicate version, claim, or publication; investigation traces are retained and readable (evidence: `tests/test_v12_durable_jobs.py`, `tests/test_v12_agent_durability.py`, `specs/v1/production-architecture.md` §V1.2 gate evidence) |
| V1.3 Production RAG | tenant-scoped indexing, re-indexing on new versions, deletion handling, evaluation | retrieval returns only the caller's tenant's evidence; a new document version re-indexes without resurrecting the old one; deleted documents leave the index; evaluation results are recorded |
| V1.4 Operational readiness | backups, alerts, rate limits, security review, rollback, retention | a restore from backup is demonstrated; alerts fire on their documented conditions; limits and retention are configured; the rollback runbook has been exercised once |

Every phase also carries the spec's production-capability list and its Lambda design constraints, not only the gate in its row:

- **Auditability** — uploads, revisions, claim edits, approvals/rejections, agent reports, and publications are recorded.
- **Observability, security, recovery** — central logs; metrics, alerts, and cost dashboards; secret management outside source control; input validation; rate limiting; prompt-injection defenses; least privilege; backup/restore; rollback; incident runbooks.
- **Lambda constraints** — short-lived HTTP is separated from long-running parsing and agent work; durable files and agent state never live in the ephemeral filesystem; cold starts, concurrency, memory, timeout, temp-storage, and DB-connection limits are designed for, not discovered.

A capability that ships without its audit and security checks is not done, and none of this is a later cleanup phase.

## Naming rules

- The tenant/manufacturer name is **"Avonbrook Precision Works (Example) Inc."** everywhere (tenant seed + DPP manufacturer field). The brief's older "AMB Manufacturing" phrasing is retired (see `docs/decisions-log.md`). In V1 it is one tenant among many: the name stays, but no code may assume it is the only tenant.
- The retrieval subsystem is **Standard RAG** (BM25+vector hybrid, RRF k=60, StandardReranker, deterministic ContextSelector, RuleGrader judge). There is no model-enhanced retrieval mode: Jev/TypeSafe was removed (see `docs/decisions-log.md` D-042).
- The public passport contract is `public_id` plus the allow-listed projection. V1 may widen that projection only through a spec change; never expose internal ids, documents, reports, or evidence text that V0 kept internal.

## Core vocabulary (exact meanings — challenge vagueness on sight)

- **Operator** — a human on the manufacturer side. In V0 that is the implicit single user of the dashboard (no auth); in V1 it is an authenticated `manufacturer-admin` or `reviewer` inside a tenant. Never the agent.
- **Tenant** — a manufacturer account and everything it owns: documents, evidence, claims, change events, passport versions, stored objects, and retrieval index. The V1 isolation boundary.
- **Role** — `manufacturer-admin | reviewer | read-only`, enforced server-side per route.
- **Public visitor** — anyone with the passport `public_id` URL; sees only the allow-listed projection.
- **Field** — a named slot in the DPP field set (`specs/requirements.md`), e.g. `net_mass_kg`; the completeness denominator.
- **Claim** — a candidate value for a field, extracted from (or manually entered against) a specific `document_version`, with 0+ evidence links and a lifecycle status. Multiple claims may compete for one field.
- **Evidence unit** — an immutable extracted passage (page/sheet/row/cell + offsets + hash) from a specific document version; provenance is mandatory and never paraphrased away.
- **Applicability tag** (`evidence_scope`) — every claim carries one of `product_level | supplier_lot | supplier_typical | unknown`. The brief's evidence rule ("a supplier's recycled % ≠ the product's recycled %") is enforced as validation logic against this tag.
- **Change event** — a detected new version of an already-ingested logical document, with investigation status and a persisted impact report.
- **Impact report** — the agent's structured, evidence-ID-cited output; it recommends only — a deterministic service flips affected claims to `needs_review`.
- **Passport version** — an immutable published snapshot; publishing is a human action; `public_id` is stable across versions.
- **Job** — a durable unit of asynchronous work (parsing, extraction, agent run) with persisted state, a retry policy, and an idempotency key. V1 replaces V0's in-process worker with this.

## Repo layout

```
backend/      FastAPI + SQLAlchemy + parsers; the agent loop is a compiled LangGraph StateGraph (D-100; hand-written and LangGraph-shaped in V0, D-045)
frontend/     Next.js + TypeScript + Tailwind
specs/        approved specifications; V1 direction in specs/v1/
docs/         audit, decisions log, brief copy (docs/source/)
seed/         demo corpus manifest, mock webpage, synthetic AT fixtures backend
tests/        backend tests (pytest) — fixtures generated by tests/fixtures/make_fixtures.py
data/         gitignored: local SQLite DB, uploads, Chroma index (V0 dev only)
scripts/      dev.sh, demo.sh, seed.sh
.kilo/plans/  V0 phase plans (historical)
```

V1 changes the same codebase; it does not fork it. Keep business logic behind the provider, storage, and database boundaries policy 5 protects, so SQLite→Postgres, local→S3, and OpenRouter→another provider stay migrations rather than rewrites, and no business logic assumes a local path beyond `UPLOAD_DIR`.

## Environment & commands

- Env vars are defined in `.env.example` (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `PUBLIC_BASE_URL`, `DATABASE_PATH`, `UPLOAD_DIR`, `LLM_PROFILE=mock|openrouter|off`; additional optional: `RAG_CONTEXT_TOKEN_BUDGET`, default 6000; **optional, external web research only:** `WEB_RESEARCH_PROFILE=off|webrouter` (default `off` = no `web_router` import, no client, no network), `WEB_RESEARCH_PROVIDER` (default `auto`; pin a slug such as `nimble` so a run's recorded provider is reproducible), `WEB_RESEARCH_MAX_RESULTS`, `WEB_RESEARCH_TIMEOUT_SECONDS`, `WEB_RESEARCH_CHUNK_CHARS`, and `NIMBLE_API_KEY` which the `webrouter` package reads from the environment itself — never a settings field, never logged).
- V1 variables are added to `.env.example` as name-only entries when their phase lands — never a value, never a real credential.
- Retrieval is **Standard RAG** only and the judge is the deterministic RuleGrader; the app must run with no remote provider configured. Local development keeps SQLite and Chroma until the database phase replaces them behind the existing boundary.
- Commands of record stay mandatory for every change, V0 or V1 (from `backend/`): `uv sync`, `uv run pytest`, `uv run ruff check .`; from `frontend/`: `npm run lint`, `npm run build`. `scripts/demo.sh` must keep passing while the V0 story has to work end to end.
- **Releasing is one command:** merge to `main` (CI green), then Actions → **Deploy** (`workflow_dispatch`, main only) or `gh workflow run Deploy -f target=all`. The run is self-verifying (build identity, auth posture, alias shift) and moves the alias back by itself when a gate fails (D-102); the one-time account setup and the manual rollback commands are in `specs/v1/lambda-s3-setup.md` §14, and nothing there is repeated per deploy.
- **Schema is Alembic's.** The app never creates tables: run `uv run --project backend alembic -c backend/alembic.ini upgrade head` (or `scripts/dev.sh`) before starting the API, and add a revision for every model change (D-056, D-059). Startup fails fast if the schema is missing.
- Ports: FastAPI `:8000`, Next.js `:3000`.
- Never commit secrets. `.env` is gitignored; `.env.example` carries only key names.

## Working protocol

- Work on a branch off `main`, one phase slice per branch, merged once its gate evidence exists. Documentation and one-line fixes may go straight to `main`; behavior changes may not.
- Specs before code: when a slice changes behavior, update the spec it touches or add the V1 spec under `specs/v1/` first, then implement.
- Append every consequential choice, every new AWS service, and every open-decision resolution to `docs/decisions-log.md` (decision / rationale / date / supersedes).
- Tests accompany each feature, including the negatives that matter for V1: another tenant's id, a repeated or replayed request, a role that must be refused. Report the actual commands and results — a green build is not evidence that a control works.
- The degraded path stays exercisable: `LLM_PROFILE=off` end-to-end (manual claim entry → approve → publish) must keep working in V1.
- When a spec and reality conflict: fix the spec or fix the code — never silently diverge; record it in the decisions log and ask before consequential changes (policy 2).
