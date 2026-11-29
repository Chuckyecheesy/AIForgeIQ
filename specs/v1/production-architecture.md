# Spec — V1 Production Architecture (documentation only — NO implementation in this window)

Per the brief §5–6: V1 turns AIForgeIQ into a secure cloud-hosted, multi-manufacturer application. **V0 implements none of this.** This document exists so V1 requirements stay recorded separately from V0 tasks (brief §14 policy 4). Hard rule: no AWS services beyond **Lambda** and **S3** without documented need, alternatives, cost/complexity implications, and owner approval.

## Candidate architecture (per brief §5, to validate — not an AWS deployment blueprint)

| Component | V1 direction | Notes / open decision |
| --- | --- | --- |
| Frontend hosting | Next.js via a serverless hosting pattern; evaluate Lambda compatibility and a suitable static/dynamic split (e.g., S3/CDN for static + Lambda for API) | **Open:** exact delivery arrangement must be validated — do not assume "all of Next.js on Lambda" is simplest |
| API layer | FastAPI on **AWS Lambda** via a Lambda-compatible adapter (e.g. Mangum-class) | Assess execution duration, memory, concurrency, cold starts, request/temp-storage limits |
| Document/asset storage | **Amazon S3** private buckets (uploaded docs, generated artifacts incl. passport QR PNGs; static assets if S3-hosting chosen) | Private + presigned access flows; per-tenant key scoping |
| Database | **PostgreSQL** (managed hosting candidate) — relational product/claim/evidence/user/audit data | **Open:** hosting selection; Lambda connection management (pooling/RDS Proxy-class option must be evaluated, not assumed) |
| Agent workflows | LangGraph durable execution, long-running jobs decoupled from request path; persist job state, retries, idempotency keys | Do not assume a synchronous Lambda request is suitable for every agent run |
| Standard RAG retrieval | Persistent, manufacturer-scoped Standard RAG retrieval indexes (hybrid BM25+vector, RRF, reranker JSI, ContextSelector) with metadata filtering, provenance, re-indexing on document-version change, and retrieval evaluation | Same naming/roles as V0 (see `specs/rag-pipeline.md`); tenant isolation is a query/index-scope property, enforced tenant-wide |
| LLM provider | Provider-independent abstraction (OpenRouter initially) — same JSI pattern as V0 | Provider changes must not rewrite business logic |

## Production capabilities to satisfy (brief §5 table; AT-017–019)

- **Multi-tenancy + roles:** authn/authz; manufacturer-admin / reviewer / read-only roles enforced server-side; tenant isolation in every API call, DB query, retrieval operation, and storage access (AT-017).
- **S3 security:** private buckets, encryption, access policies, upload/download authorization, file validation, retention/deletion policies (AT-018).
- **Database:** migrations, backup/restore, indexes, transactional updates.
- **Agent reliability:** persisted job state, safe retries (idempotency keys prevent duplicate versions/claims/publications), timeout/rate-limit handling, retained investigation traces (AT-019).
- **RAG reliability:** durable tenant-scoped indexes, re-indexing on new versions, deletion handling, retrieval evaluation.
- **Auditability:** record uploads, revisions, claim edits, approvals/rejections, agent reports, publications.
- **Observability + security + recovery:** central logs, metrics/alerts/cost dashboards, secret management outside source control, input validation, rate limiting, prompt-injection defenses, least privilege, backup/restore, rollback, incident runbooks.

## Explicitly not auto-approved AWS additions (brief §6)

API Gateway, CloudFront, Cognito, RDS/Aurora, DynamoDB, SQS, Step Functions, EventBridge, ECS, and others: each requires a documented need, alternatives comparison, cost/complexity estimate, and owner sign-off. API Gateway in particular is an **open decision**, not an assumption (brief §16).

**The five open decisions** — API Gateway, the frontend hosting pattern, managed Postgres hosting and pooling, the auth provider, and the secret mechanism — are written up with need, alternatives, published cost, complexity and a recommendation in [`v1.0-decision-brief.md`](./v1.0-decision-brief.md). That brief is a proposal; nothing is adopted until its sign-off table is completed (D-064).

## Lambda design constraints (brief §6)

Separate short-lived HTTP from long-running parsing/agent work; design async processing beyond request limits; idempotency keys on retries; account for cold starts/concurrency/memory/timeouts/temp storage/DB connection limits; never store durable files or agent state only in Lambda's ephemeral filesystem; keep secrets outside source control via a chosen V1 secret mechanism.

## V1 roadmap (brief §13)

V1.0 Foundation (cloud deploy design; Lambda packaging; S3 private storage; DB selection; environments/secrets) → V1.1 Multi-manufacturer (auth, roles, tenant isolation, audit) → V1.2 Reliable AI workflows (persistent jobs, retry/idempotency, durable agent state) → V1.3 Production RAG (tenant-scoped indexing, re-indexing, evaluation) → V1.4 Operational readiness (backups, alerts, rate limits, security review, rollback, retention). Phases are a proposed roadmap, not a first-release promise; prioritize security, data isolation, reliable storage, recoverable workflows first.

## V1.2 gate evidence (2026-11-29)

AT-019 is demonstrated locally ahead of the cloud phases it belongs to (D-057, D-058). Everything here runs with SQLite, no remote provider and no AWS account.

- **Durable work queue:** `processing_jobs` carries ingestion and agent investigations, one row per target under an idempotency key, claimed by conditional update with a lease and bounded by `max_attempts`. `tests/test_v12_durable_jobs.py` (9 tests) proves enqueue idempotency, an exclusive claim, expired-lease reclaim, an exhausted budget ending `failed`, a failed job re-enqueued as the same row, `POST /process` returning 200 with exactly one job row, and a job queued by an HTTP process drained by `backend.app.worker --once` in a separate process.
- **Agent durability:** `run_investigation` checkpoints `agent_runs.trace` after every iteration; a retry closes the abandoned run as `interrupted` and opens a new one rather than overwriting it; `POST /api/change-events/{id}/investigate` claims and runs the durable `agent` job so a process death mid-run leaves recoverable work. `tests/test_v12_agent_durability.py` (4 tests) covers the crash/reclaim/retry path and the stopped-server case.
- **Readable traces:** `GET /api/change-events/{id}/agent-runs` returns every attempt for an event with its full trace, interrupted runs included; `GET /api/change-events` carries `agent_runs` summaries beside the existing `agent_run`, so `/change` is unchanged.
- **Commands of record:** `uv run pytest` → 264 passed; `uv run ruff check .` → clean; `scripts/demo.sh` → DEMO: PASS.
- **Still open for V1.0:** the lease is a SQLite-friendly conditional update rather than a Postgres row lock, and a retried agent attempt replans from the start instead of resuming a half-finished loop. A lost lease can duplicate a claim set on ingestion; neither is a correctness problem for evidence, but both are revisit items once the database moves.

## V1.1a progress (2026-11-29) — the scoping spine

This records the increments that built the isolation boundary: the first with SQLite, no provider and no AWS (D-060), later ones on the real Postgres project behind Supabase Auth. The gate itself is demonstrated in **§V1.1 gate evidence** below.

- **Principal:** `backend/app/tenancy.py` resolves the caller from `request.app.state.principal_resolver` (the seam a provider session plugs into) or, with `TENANCY_MODE=demo` and no provider, from the single seeded manufacturer. No client-supplied value participates. `TENANCY_MODE=enforced` answers `401` without a resolved principal.
- **404, not 403:** a not-yours product, claim, claim-evidence unit, document, evidence unit or conflict is indistinguishable from a missing one.
- **Roles:** `manufacturer-admin` publishes; `reviewer` decides/assesses/defers/resolves/recalculates/ingests; `read-only` reads. Checked on the server in each mutating route.
- **Scoped:** product read/preview/publish/recalculate, product claims, manual claims, the seven claim decisions plus evidence assessment, conflicts (resolve + list), approval records, claim evidence, the evidence picker, documents list/upload/version confirmation, `POST /process`. Scoped uploads must name an owned product and the duplicate-hash check is tenant-filtered.
- **Retrieval (second increment, D-061):** `/api/search` and `/api/ask` intersect every result with the caller's evidence-id set, so a request filter can only narrow it; `/api/ask` 404s on a foreign `product_id`. The BM25 rebuild is per manufacturer (`app.state.bm25_by_tenant`) and ingestion/research keep it current, so a scoped query never ranks another tenant's corpus. The vector collection is still physically shared but filtered on every query; per-tenant namespaces are V1.3's gate.
- **Change events (second increment, D-061):** list, detail, agent-runs, investigate, apply and resolve resolve ownership through `change_events → documents → products` and answer 404 across tenants; create/investigate/apply/resolve require reviewer-or-admin. `ChangeImpactTools(product_id=…)` bounds every agent read to the event's product.
- **Calculations, reconciliation, research and dashboard (third increment, D-062):** calculation list/get/approve, reconciliation list/detail, research runs and source-claim creation, and the dashboard summary all filter or 404 by the caller's products; approving a calculation and creating a research source claim require reviewer-or-admin. A scoped research run must name an owned product (400 without, 404 for a foreign one).
- **Citations (D-063):** a claim's evidence ids are checked against the caller's corpus on edit, manual entry and evidence assessment; a foreign unit is 404 and writes nothing, and a stale cross-tenant `claim_evidence` link is not authorization.
- **Version history (third increment, D-062):** there is no download route; the `versions` array on `GET /api/documents` is the history and is filtered by document ownership, so `storage_key` is returned only for owned documents. Object keys are still `{version.id}_{filename}` — tenant-prefixed keys are V1.0's storage decision.
- **Enforced mode (D-065):** `tests/test_v11_enforced_mode.py` asserts the request table covers every registered `/api` path and method, that all 39 operator routes answer 401 with no resolved principal under `TENANCY_MODE=enforced`, and that health and the token-only passport stay reachable. `Base.metadata` now sorts without the cyclic-FK warning, so the Postgres migration's first prerequisite is cleared.
- **Closed since:** the real identity provider (D-072), `TENANCY_MODE=enforced` as the only mode allowed with a configured provider (D-077), tenant-prefixed object keys (D-076) and per-tenant vector collections (D-077).
- **Audit identity (D-082):** every mutating decision records the resolved principal's name — the verified email, or the subject when the provider sent none — instead of the literal `operator`, and a body-supplied `actor` is ignored once a session resolved the caller. Manual claim entry, all seven claim decisions, evidence assessment, conflict resolution, calculation approval, research-sourced claim creation, change-event acknowledgement and publication take the identity from the principal. The demo principal keeps V0's behaviour, so the agent-actor refusal (AT-016) still applies where there is no session. The **role** is not yet stored on the audit row; that needs a column and is an open decision.
- **Second seeded manufacturer:** `scripts/seed_demo_data.py` now also seeds manufacturer 2 ("Northline Instruments (Example) Ltd.", `NLI-410`) through the same API path, with a public supplier datasheet that is byte-identical to one of tenant 1's documents — legal because version uniqueness is per tenant (D-075). Tenant 2 also holds a published passport version and a change event (a second immutable version of its datasheet), so every family the gate names has real rows on both sides. The run asserts twelve isolation properties: cross-tenant product/claims/search, passport preview and change-event reads answer 404 in both directions; each document list holds only its own versions; tenant 2's own passport version resolves publicly and its own event is visible to it; and every stored key carries the tenant prefix.
- **Left open:** the audit row still does not record the role (needs a column); `read-only` has no real account, so its refusals are covered by the test suite rather than a live session; and the demo accounts share the password `example` on a live project, which must be rotated before the project is shared. `GET /api/passport/{public_id}` stays public by design.
- **Demo unchanged:** with no resolver the principal is unscoped and every surface behaves as V0; the dashboard test asserts it still sees both seeded tenants.
- **Evidence:** `tests/test_v11_tenancy.py` (8), `tests/test_v11_retrieval_change_scope.py` (7) and `tests/test_v11_remaining_scope.py` (6) — 21 tests over two seeded tenants with resolver-injected principals — plus the unchanged V0 suite and `scripts/demo.sh`.

## V1.1 gate evidence (2026-11-29) — AT-017 met

AT-017 is demonstrated with real Supabase sessions against the enforced backend (`:8011`, Postgres on the live project, `TENANCY_MODE=enforced`) — not with resolver-injected principals. Three accounts exist in `auth.users`, each with a `memberships` row: `admin@avonbrook.example` (tenant 1, `manufacturer-admin`), `reviewer@avonbrook.example` (tenant 1, `reviewer`) and `admin@northline.example` (tenant 2, `manufacturer-admin`). Sign-in is the frontend's own path — password grant against `https://roxswlnlhqftvgwcjfdx.supabase.co`, access token as the bearer on every call — and `last_sign_in_at` is populated for all three.

**Probe:** `scripts/at017_probe.py` takes `AT017_TOKEN_A` / `AT017_TOKEN_B` from the environment (never arguments, never printed, never written to disk), resolves each session's tenant from `GET /api/dashboard`, refuses to run when both tokens land in one tenant, and prints one `PASS|FAIL|SKIP` row per request. It defaults to loopback and needs `--allow-remote` otherwise; rows gate on isolation, never on retrieval ranking.

**Run 1 — two admins** (`admin@avonbrook.example` vs `admin@northline.example`):

```
--- gate evidence ---
AT-017 probe · http://127.0.0.1:8011 · 25 PASS · 0 FAIL · 2 SKIP
tenant A products [1] · tenant B products [2]
```

**Run 2 — reviewer vs tenant 2** (`reviewer@avonbrook.example` vs `admin@northline.example`, `AT017_ROLE_A=reviewer`):

```
--- gate evidence ---
AT-017 probe · http://127.0.0.1:8011 · 26 PASS · 0 FAIL · 1 SKIP
tenant A products [1] · tenant B products [2]
```

What the rows establish, in both directions wherever an id is involved:

- **products, claims, evidence units:** `GET /api/products/{other}`, `/claims`, `/api/evidence?product_id={other}` answer 404; each tenant's own answers 200 (88 claims for tenant 1, 18 for tenant 2).
- **retrieval:** `GET /api/search?q=aluminium&product_id={other}` answers 404. An unscoped query for the other tenant's exact document title returns none of it (`no B title in A's results`); the same query on one's own title answers 200 and only notes whether the document ranked, which is not an isolation property.
- **documents and objects:** version-id sets are disjoint (14 vs 2), every `storage_key` carries one tenant prefix and the prefixes differ (`A ['1'] · B ['2']`).
- **passport versions:** cross-tenant preview answers 404; each tenant's own preview answers 200 with `public_id`s `3c3886b2…` (tenant 1) and `3995c81b…` (tenant 2); both buyer URLs answer 200, marked *public contract, by design*.
- **change events:** cross-tenant detail answers 404 (event #3 vs #1); each tenant lists its own (2 vs 1).
- **roles:** `POST /api/products/1/passport/publish` as the reviewer answers 403. The run never publishes.

`SKIP` rows are the role assertions that do not apply to an admin side. No row failed and both runs exited 0.

**Frontend:** the built dashboard (`http://127.0.0.1:3000`, client-side Supabase session, bearer on every call) signs in against the live project — the D-078 path, previously unexercised. Signed in as `reviewer@avonbrook.example` and then as `admin@avonbrook.example`, the workspace carries one heading, "Avonbrook Precision Works (Example) Inc. — AMB-230" (`PRODUCT · AMB-230 / LH-SB-0230`), and the page contains no `NLI-410` anywhere; the same dashboard through the tenant-2 token lists only `NLI-410`. Neither session offers a product switch, because there is no client-side product choice to switch.

## V0→V1 migration note

The V0 codebase keeps provider (LLMProvider and Reranker JSIs), storage (UPLOAD_DIR abstraction), and database (SQLAlchemy models) boundaries that permit this migration without re-architecture: the same claim/evidence/change_event/passport schema moves to Postgres; the same litigation secrets remain env-provided; business logic never assumes local paths beyond `UPLOAD_DIR`. No V1 code is to be written during the hackathon window.
