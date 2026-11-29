# Spec — Architecture

## Components (all local-first)

- **frontend/** — Next.js 15 + TypeScript + Tailwind. Port `:3000`. Four experiences (see `specs/frontend-specification.md`) + public passport route (no auth; URL-space separation).
- **backend/** — FastAPI on `:8000` (uvicorn), SQLAlchemy 2.x on **SQLite** (`data/db.sqlite`), Pydantic schemas everywhere. See `specs/api-specification.md`.
- **Bounded pipelines (LangGraph-shaped; LangGraph itself is not a V0 dependency — D-045)** — two:
  - `ingestion_graph`: parse → classify (doc_type, relevance, PII gate) → extract claims (LLM or skip when `LLM_PROFILE=off`) → retrieve via Standard RAG → link evidence + support assessment (RuleGrader default, optional Jev judge) → validate (conflicts / gaps / applicability).
  - `agent_graph` (Change Impact Agent): a planner (`backend/app/agent/planner.py`) chooses the next of the 6 read-only tools, one per iteration, ≤6 iterations, observing each result → structured impact report. `RulePlanner` under `LLM_PROFILE=mock|off`; a model planner under `LLM_PROFILE=openrouter`. The report write is never a planner choice. See `specs/autonomous-change-impact-agent.md`.
- **Retrieval (Standard RAG; optional RAG-Jev enhancement)** — rank-bm25 + sentence-transformers `all-MiniLM-L6-v2` embeddings in a persistent **Chroma** collection (`data/chroma`) with metadata filters; RRF fusion (k=60); standard rerank; deterministic ContextSelector. Jev is an optional enhancement (`JEV_PROFILE=jev`, docs-verified first) in the rerank/judge positions, never initialized when disabled. See `specs/rag-pipeline.md`.
- **Parsers** — PyMuPDF (PDF page text blocks), openpyxl (XLSX sheet/row/cell), httpx (webpage fetch, demo mock site), plaintext fallback. See `specs/document-ingestion.md`.
- **Providers (JSIs, one interface, env-switched):**
  - `LLMProvider.extract_claims(units, part_number, doc_type)` → OpenRouter (`LLM_PROFILE=openrouter`: strict JSON schema over the 25-field set, `temperature: 0`, `provider.require_parameters`, every candidate bound to a supplied `evidence_unit_id`, deterministic fallback on outage — D-021) | deterministic MockLLM (`mock`) | unavailable (`off` → auto-extraction skipped; manual entry path).
  - `JevProvider.judge(question, context, format)` → Jev via HTTP (`JEV_PROFILE=jev`, **docs-verified before wiring**) | RuleGrader (`rule`, default; also the default when `JEV_PROFILE`/the whole `JEV_*` family is unset). Calibrated-probability-compatible output shape for both.
  - `Reranker.rerank(query, units) → reranked units` → StandardReranker (deterministic, zero-network; default) | JevReranker (`JEV_PROFILE=jev`, lazy init, docs-verified; never initialized when disabled). The same interface keeps a future cross-encoder drop-in legal (D-011).
- **QR** — Python `qrcode` lib; PNG endpoint encodes `${PUBLIC_BASE_URL}/passport/{public_id}`.

## Deterministic core (non-negotiable separation)

All approvals/rejections, status transitions (incl. change-event `verified→needs_review` flips), completeness computation, passport versioning, publication, and public projection live in plain, tested Python services — **never** in LLM/agent code. The agent recommends; deterministic services decide (see `specs/claim-lifecycle.md`).

## Data flow

```
upload → sha256 → document_versions (immutable; bytes in UPLOAD_DIR)
  → [background worker] ingestion_graph:
      parse → classify/PII-gate → extract → Standard RAG retrieve → evidence link → validate
  → claims (+evidence units, conflicts/gaps) → Review Center (human approve/reject/edit)
  → publish (human) → passport_versions (immutable snapshot, public_id stable) → QR
new version of existing doc (human confirm) → change_event(kind=revision) → agent_graph investigation
different documents disagree on one field (deterministic recency, D-048) → change_event(kind=cross_document)
  → impact_report (recommend only) → deterministic service flips claims → needs_review
  → re-approval → republish v2 (public_id/QR unchanged)
```

## Processing model

`POST /api/products/{id}/process` enqueues an **in-process background worker thread**; status on `document_versions.ingest_status` ∈ `queued|parsing|extracting|linking|complete|failed` (+error); clients poll. Single operator, no external queue (V1 replaces with durable jobs — `specs/v1/`).

## Port map & repo layout

FastAPI `:8000` (docs at `/docs`), Next.js `:3000`. Directories: `backend/`, `frontend/`, `specs/`, `docs/`, `seed/`, `tests/`, `data/` (gitignored), `scripts/`.

## Degraded ladder (feasibility beats richness)

1. `LLM_PROFILE=openrouter` + optional `JEV_PROFILE=jev` — full pipeline; enhanced mode (Jev endpoint docs-verified first).
2. `JEV_PROFILE=rule` **(default)** — **Standard RAG fully active**; RuleGrader judges; demo unaffected.
3. `LLM_PROFILE=off` → auto-extraction skips; operator enters claims manually against versioned sources; retrieval/search and `/api/ask` search-parity still live.
4. All providers off and the **entire `JEV_*` env family unset** → ingestion + BM25/vector search + evidence inspection + manual verify/publish. **R12 path; rehearsed and test-covered.**

## Security/safety baseline (brief §7–8)

- Public API = URL-space separation only (`/api/passport/*` reads a projection, never base tables; allow-listed fields only).
- Document content is untrusted data: parse-after-classify; doc text never enters prompts as instructions; validated Pydantic tool outputs only (prompt-injection defense).
- PII/internal docs excluded by seed-manifest allow-list before indexing; scan of public responses for internal markers in tests.
- Secrets only in `.env` (gitignored); `.env.example` carries key names only.

## Risks & cut-order (from plan Part F)

Jev unverifiable → never wired; Standard RAG unaffected (RuleGrader stays in the same interface position as the deterministic judge). OpenRouter flaky → MockLLM rehearsal + cached demo DB snapshot. Time crunch cuts, in reverse priority: (0) `/api/ask` grounded-answer feature, (1) Chroma semantic → BM25-only, (2) agent iterations 6→2, (3) UI polish. **Never cut:** approval gate, allow-list projection, provenance, versioning, QR.
