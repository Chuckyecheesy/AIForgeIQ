# Spec — Architecture

## Components (all local-first)

- **frontend/** — Next.js 15 + TypeScript + Tailwind. Port `:3000`. Four experiences (see `specs/frontend-specification.md`) + public passport route (no auth; URL-space separation).
- **backend/** — FastAPI on `:8000` (uvicorn), SQLAlchemy 2.x on **SQLite** (`data/db.sqlite`), Pydantic schemas everywhere. See `specs/api-specification.md`.
- **LangGraph** — two graphs:
  - `ingestion_graph`: parse → classify (doc_type, relevance, PII gate) → extract claims (LLM or skip when `LLM_PROFILE=off`) → retrieve via RAG-Jev → link evidence + support assessment → validate (conflicts / gaps / applicability).
  - `agent_graph` (Change Impact Agent): bounded loop ≤6 iterations over 6 read-only tools → structured impact report. See `specs/autonomous-change-impact-agent.md`.
- **Retrieval (RAG-Jev)** — rank-bm25 + sentence-transformers `all-MiniLM-L6-v2` embeddings in a persistent **Chroma** collection (`data/chroma`) with metadata filters; RRF fusion; **Jev gate** (or deterministic RuleGrader). See `specs/rag-pipeline.md`.
- **Parsers** — PyMuPDF (PDF page text blocks), openpyxl (XLSX sheet/row/cell), httpx (webpage fetch, demo mock site), plaintext fallback. See `specs/document-ingestion.md`.
- **Providers (JSIs, one interface, env-switched):**
  - `LLMProvider.generate_structured(prompt, pydantic_model)` → OpenRouter (`LLM_PROFILE=openrouter`) | deterministic MockLLM (`mock`) | unavailable (`off` → auto-extraction skipped; manual entry path).
  - `JevProvider.judge(question, context, format)` → Jev via HTTP (`JEV_PROFILE=jev`, **docs-verified before wiring**) | RuleGrader (`rule`, default). Calibrated-probability-compatible output shape for both.
- **QR** — Python `qrcode` lib; PNG endpoint encodes `${PUBLIC_BASE_URL}/passport/{public_id}`.

## Deterministic core (non-negotiable separation)

All approvals/rejections, status transitions (incl. change-event `verified→needs_review` flips), completeness computation, passport versioning, publication, and public projection live in plain, tested Python services — **never** in LLM/agent code. The agent recommends; deterministic services decide (see `specs/claim-lifecycle.md`).

## Data flow

```
upload → sha256 → document_versions (immutable; bytes in UPLOAD_DIR)
  → [background worker] ingestion_graph:
      parse → classify/PII-gate → extract → RAG-Jev retrieve → evidence link → validate
  → claims (+evidence units, conflicts/gaps) → Review Center (human approve/reject/edit)
  → publish (human) → passport_versions (immutable snapshot, public_id stable) → QR
new version of existing doc (human confirm) → change_event → agent_graph investigation
  → impact_report (recommend only) → deterministic service flips claims → needs_review
  → re-approval → republish v2 (public_id/QR unchanged)
```

## Processing model

`POST /api/products/{id}/process` enqueues an **in-process background worker thread**; status on `document_versions.ingest_status` ∈ `queued|parsing|extracting|linking|complete|failed` (+error); clients poll. Single operator, no external queue (V1 replaces with durable jobs — `specs/v1/`).

## Port map & repo layout

FastAPI `:8000` (docs at `/docs`), Next.js `:3000`. Directories: `backend/`, `frontend/`, `specs/`, `docs/`, `seed/`, `tests/`, `data/` (gitignored), `scripts/`.

## Degraded ladder (feasibility beats richness)

1. `LLM_PROFILE=openrouter JEV_PROFILE=jev` — full pipeline (Jev endpoint docs-verified first).
2. Jev off/edge-fail → RuleGrader (same interface) — demo unaffected.
3. OpenRouter off → auto-extraction skips; operator enters claims manually against versioned sources; retrieval/evidence inspection still live.
4. Both off → ingestion + BM25/vector search + evidence inspection + manual verify/publish. **R12 path; rehearsed and test-covered.**

## Security/safety baseline (brief §7–8)

- Public API = URL-space separation only (`/api/passport/*` reads a projection, never base tables; allow-listed fields only).
- Document content is untrusted data: parse-after-classify; doc text never enters prompts as instructions; validated Pydantic tool outputs only (prompt-injection defense).
- PII/internal docs excluded by seed-manifest allow-list before indexing; scan of public responses for internal markers in tests.
- Secrets only in `.env` (gitignored); `.env.example` carries key names only.

## Risks & cut-order (from plan Part F)

Jev unverifiable → RuleGrader (interface-identical). OpenRouter flaky → MockLLM rehearsal + cached demo DB snapshot. Time crunch cuts, in reverse priority: (1) Chroma semantic → BM25-only, (2) agent iterations 6→2, (3) UI polish. **Never cut:** approval gate, allow-list projection, provenance, versioning, QR.
