# AIForgeIQ

Agentic Manufacturing Knowledge & Evidence-backed Digital Product Passport (V0 hackathon prototype).

AIForgeIQ ingests manufacturer documents, extracts candidate product attributes, links every claim to traceable source evidence, flags conflicts and gaps, and publishes a buyer-facing Digital Product Passport (DPP) with QR access. An autonomous **Change Impact Agent** investigates how new document versions affect previously approved claims — it recommends, a human decides, deterministic code enforces.

An **evidence reconciliation** pass classifies each new claim against existing ones (correction / typo / duplicate / superseding / contradiction / insufficient), and a **deterministic calculation engine** derives `carbon_footprint_per_part` (passport-visible), material purchase cost and multi-country sourcing % (internal-only) from verified claims — no LLM arithmetic, full audit history, recalculation on approved change, and a five-action human approval workflow (accept / override / reject / request evidence / defer). See `docs/decisions-log.md` D-026.

Because every material and origin claim is version-pinned to a verbatim passage and tagged product-level vs. lot vs. supplier-typical, the same chain is what a customs file needs to support USMCA/CUSMA treatment: evidence only — the platform makes no origin, classification or tariff determination. See `docs/origin-and-tariff-evidence.md`.

An optional **external web research** layer (`WebResearchService`, Nimbleway WebRouter) acquires public regulation, rules-of-origin, tariff, environmental and DPP sources as provenance-stamped evidence (`doc_type="web_research"`: URL, retrieval timestamp, content hash, char offsets) for a human to cite: each source card on `/research` creates a `needs_review` claim that links the evidence unit (`POST /api/research/sources/{evidence_id}/claims`). The layer never creates, approves or publishes a claim on its own, and the publish gate refuses a passport block supported only by external research, so a quoted regulation cannot stand in for the manufacturer's own document. It is off unless `WEB_RESEARCH_PROFILE=webrouter`. See `specs/web-research.md` and `docs/decisions-log.md` D-027/D-029.

Demo tenant: **Avonbrook Precision Works (Example) Inc.**, product **AMB-230** (TIG-welded aluminium sensor bracket).

## Quickstart (local-first)

Prerequisites: [uv](https://docs.astral.sh/uv/) (Python), Node.js 20+ (Next.js). Everything runs locally; no cloud services in V0.

```bash
# 1. Backend (FastAPI :8000)
cd backend
uv sync
cp ../.env.example ../.env        # add your OPENROUTER_API_KEY (optional — degraded mode works without)
uv run python -m backend.seed     # create DB + demo seed data

# 2. Frontend (Next.js :3000)
cd ../frontend
npm install

# 3. Run both
cd ..
scripts/dev.sh                   # or run uvicorn / next dev separately
```

Open <http://localhost:3000>. `/` is the Knowledge Workspace (document library, processing strip, grounded Ask box over `POST /api/ask`), `/evidence` hosts the operator Reconciliation and Calculation panels, `/research` the external research panel, `/change` the Change Impact Center, and `/passport/{public_id}` the public buyer view. Demo: `scripts/demo.sh` (full story) and `LLM_PROFILE=off scripts/demo.sh` (degraded, no providers); the narrated walk-through is `docs/demo-runbook.md`.

## Schema migrations

Schema changes are versioned with Alembic (`backend/migrations/`), resolved from `DATABASE_PATH`. The app never creates its schema: it checks it at startup and fails with the command to run if tables are missing. `scripts/dev.sh` and `scripts/demo.sh` migrate first; if you start uvicorn by hand, run the command below (D-059).

```bash
cd backend && uv run alembic upgrade head
```

## Environment variables

Copy `.env.example` to `.env`. Key switches:

| Var | Purpose |
| --- | --- |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | Generative LLM provider (structured claim extraction, agent reasoning) |
| `LLM_PROFILE` | `mock` \| `openrouter` \| `off` — deterministic MockLLM for tests; `off` = degraded mode |
| `RAG_CONTEXT_TOKEN_BUDGET` | **Optional** — token budget for whole-unit context selection (default `6000`) |
| `WEB_RESEARCH_PROFILE` | `off` (default) \| `webrouter` — external web research via Nimbleway WebRouter. `off` imports nothing and makes no network call; `NIMBLE_API_KEY` (read by the `webrouter` package itself) is optional because its base install uses keyless tiers |
| `WEB_RESEARCH_PROVIDER` | `auto` (default) or a pinned backend slug (`nimble`, `tavily`, `exa`, `firecrawl`, …) — `auto` may rotate between keyless backends, so pin one when a run's recorded provider must be reproducible. The panel at `/research` lists the selectable backends |
| `PUBLIC_BASE_URL` | Base URL encoded into passport QR codes |
| `DATABASE_PATH`, `UPLOAD_DIR` | SQLite DB path, upload root (both under gitignored `data/`) |

Degraded ladder: Standard RAG is the only retrieval path and needs no remote provider; OpenRouter off → manual claim entry; all providers off → ingestion + Standard RAG search (+ `/api/ask` search parity) + evidence inspection + manual verify/publish still work end-to-end.

## Ports

- FastAPI: `http://localhost:8000` (docs at `/docs`)
- Next.js: `http://localhost:3000`

For phone-scannable QR codes, set `PUBLIC_BASE_URL=http://<your-LAN-IP>:3000`.

## Docs & specs

- Project brief (source): `docs/source/AIForgeIQ_Project_Brief_V0_V1.pdf`
- Specifications (source of truth): `specs/`
- Documentation audit & verified evidence baseline: `docs/documentation-audit.md`
- Origin & tariff evidence (what is proven, what is explicitly not determined): `docs/origin-and-tariff-evidence.md`
- Decisions log: `docs/decisions-log.md`
- Agent engineering rules: `AGENTS.md`

## Tests

From `backend/`: `uv run pytest` and `uv run ruff check .`. From `frontend/`: `npm run lint`, `npm run build`. Acceptance tests AT-001–016 run on clearly-labeled synthetic fixtures (the real-corpus demo is separate).

### Browserless managed browsers (optional)

One Playwright workflow is connected to [Browserless](https://docs.browserless.io/baas/quick-start): the public-page example in `frontend/browserless/smoke.spec.ts`, run through `frontend/playwright.browserless.config.ts`. It runs only when the token is exported, because Playwright reads the process environment and never `.env`:

```bash
export BROWSERLESS_TOKEN=...        # https://browserless.io/account/
cd frontend && npm run e2e:browserless
```

The endpoint is `wss://production-sfo.browserless.io/chromium/playwright` — the Playwright-native protocol path, not CDP — and `BROWSERLESS_ENDPOINT` in that config is the one constant to change for London or Amsterdam. The workflow has its own config so the example needs no account beyond the token: `playwright.config.ts` starts the throwaway stack, and a managed browser in the cloud cannot reach the `127.0.0.1` pages that suite drives, so `npm run e2e` keeps the bundled browser.

Real-corpus gate (Phase 3, offline, throwaway DB): `uv run --project backend python scripts/verify_real_corpus.py` uploads the six real Avonbrook AMB-230 documents and asserts verbatim provenance, the 1.24 vs 1.42 kg conflict, the `[TBD]` gaps, French provenance and AMB-230 product scoping. Exit code 0 = gate passes.

## Scope note

V0 is a local-first hackathon prototype: no auth (URL-space separation only), no multi-tenant, no AWS. V1 production architecture is documented in `specs/v1/` only — not implemented in this window.
