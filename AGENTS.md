# AGENTS.md — Engineering Rules for AI Coding Agents (AIForgeIQ)

Read this file completely before making any change. Then read the relevant specification in `specs/` before touching the area it covers. Approved specifications are the source of truth.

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

Additional hard rules from the owner:

- **No code before Phase 0 docs** (the docs you are reading now).
- **No autonomous publishing.** A human approves claims and presses publish; the public passport updates only through that human action (brief AT-013/016).
- **No AWS work in V0.** V1 material lives in `specs/v1/` only.
- **Never ingest or publicly expose privacy-trap files** (`99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, internal ISO memos with PII). The demo corpus is defined by the seed manifest allow-list; tests assert this.
- **Verified PDF facts are facts; planning-time inferences are not.** `docs/documentation-audit.md` records which is which. Do not present an inference as fact.
- **The Jev API must be verified against official TypeSafe AI docs before wiring** — do NOT fabricate the endpoint, auth, or response schema. The RuleGrader fallback ships first and implements the same interface.
- **Jev must not be initialized when `JEV_PROFILE != jev`** (`rule` or unset ⇒ no Jev HTTP client is ever constructed, no remote call attempted).

## Naming rules

- The tenant/manufacturer name is **"Avonbrook Precision Works (Example) Inc."** everywhere (tenant seed + DPP manufacturer field). The brief's older "AMB Manufacturing" phrasing is retired (see `docs/decisions-log.md`).
- The **default retrieval subsystem is "Standard RAG"** (BM25+vector hybrid, RRF k=60, StandardReranker, deterministic ContextSelector). **"RAG-Jev"** names only the **optional Jev-enhanced configuration** (Jev rerank + Jev judge active, `JEV_PROFILE=jev`). **"Jev"** is the classification model from TypeSafe AI alone. Never write "Jev-RAG", "JEV RAG", or "jev-rag" in AIForgeIQ-authored docs and code identifiers where avoidable (see `docs/decisions-log.md` D-010).

## Core vocabulary (exact meanings — challenge vagueness on sight)

- **Operator** — the implicit single manufacturer user of the dashboard in V0 (no auth, no accounts; `users` table is a stub).
- **Public visitor** — anyone with the passport `public_id` URL; sees only the allow-listed projection.
- **Field** — a named slot in the DPP field set (`specs/requirements.md`), e.g. `net_mass_kg`; the completeness denominator.
- **Claim** — a candidate value for a field, extracted from (or manually entered against) a specific `document_version`, with 0+ evidence links and a lifecycle status. Multiple claims may compete for one field.
- **Evidence unit** — an immutable extracted passage (page/sheet/row/cell + offsets + hash) from a specific document version; provenance is mandatory and never paraphrased away.
- **Applicability tag** (`evidence_scope`) — every claim carries one of `product_level | supplier_lot | supplier_typical | unknown`. The brief's evidence rule ("a supplier's recycled % ≠ the product's recycled %") is enforced as validation logic against this tag.
- **Change event** — a detected new version of an already-ingested logical document, with investigation status and a persisted impact report.
- **Impact report** — the agent's structured, evidence-ID-cited output; it recommends only — a deterministic service flips affected claims to `needs_review`.
- **Passport version** — an immutable published snapshot; publishing is a human action; `public_id` is stable across versions.

## Repo layout

```
backend/      FastAPI + LangGraph + SQLAlchemy + parsers (uv-managed)
frontend/     Next.js + TypeScript + Tailwind
specs/        approved specifications (source of truth)
docs/         audit, decisions log, brief copy (docs/source/)
seed/         demo corpus manifest, mock webpage, synthetic AT fixtures backend
tests/        backend tests (pytest) — fixtures generated by tests/fixtures/make_fixtures.py
data/         gitignored: SQLite DB, uploads, Chroma index
scripts/      dev.sh, demo.sh, seed.sh
```

## Environment & commands

- Env vars are defined in `.env.example` (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `PUBLIC_BASE_URL`, `DATABASE_PATH`, `UPLOAD_DIR`, `LLM_PROFILE=mock|openrouter|off`; **optional, Jev enhancement only:** `JEV_API_URL`, `JEV_API_KEY`, `JEV_PROFILE=rule|jev` — unset means Standard RAG only; additional optional: `RAG_CONTEXT_TOKEN_BUDGET`, default 6000; **optional, external web research only:** `WEB_RESEARCH_PROFILE=off|webrouter` (default `off` = no `web_router` import, no client, no network), `WEB_RESEARCH_PROVIDER` (default `auto`; pin a slug such as `nimble` so a run's recorded provider is reproducible), `WEB_RESEARCH_MAX_RESULTS`, `WEB_RESEARCH_TIMEOUT_SECONDS`, `WEB_RESEARCH_CHUNK_CHARS`, and `NIMBLE_API_KEY` which the `webrouter` package reads from the environment itself — never a settings field, never logged). **No `TYPESAFE_API_KEY` variable exists or will be introduced.**
- Env vars for `JEV_*` configure the **optional Jev enhancement provider**; the default retrieval architecture is **Standard RAG**, which must run with the entire `JEV_*` family absent from the environment.
- Commands of record (run from `backend/`): `uv sync`, `uv run pytest`, `uv run ruff check .`; from `frontend/`: `npm run lint`, `npm run build`. Demo: `scripts/demo.sh`. Ports: FastAPI `:8000`, Next.js `:3000`.
- Never commit secrets. `.env` is gitignored; `.env.example` carries only key names.

## Working protocol

- Follow the phase plan in `.kilo/plans/` (checkpoint-gated). Report actual commands and results at each checkpoint.
- Append every consequential choice to `docs/decisions-log.md` (decision / rationale / date / supersedes).
- Tests accompany each feature; the degraded-mode path (`LLM_PROFILE=off`, with `JEV_PROFILE=rule` **or the `JEV_*` environment unset**) must stay exercisable end-to-end (manual claim entry → approve → publish).
- When a spec and reality conflict: fix the spec or fix the code — never silently diverge; record it in the decisions log and ask before consequential changes.
