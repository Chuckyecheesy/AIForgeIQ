# Spec — Frontend (Next.js + TypeScript + Tailwind)

Port `:3000`. Provenance-first: no claim, conflict, or gap renders without its source summary; no public surface ever renders internal data. Keyboard-degradable (Tab/Enter throughout, no drag-only interactions). Clean, minimal Tailwind — polish is the first cut-order casualty, never correctness.

## Routes & experiences (brief §10's four)

### `/` — Knowledge Workspace (operator)
- Product overview card (AMB-230/LH-SB-0230, manufacturer address, 10. upload target product selector).
- Document library: table of documents with classifier tags (`doc_type`, `language`, `relevance`), version badge (v1/v2+), sha256 short, upload date; noise/privacy_blocked rows visible with parked reason (never silent).
- **Processing activity strip:** live polling (`GET /api/documents`) per-version `ingest_status` badges: `queued → parsing → extracting → linking → complete|failed|unparseable|parked` (error surface inline); `provider_status` (active `llm`/`jev` profiles, incl. rule-fallback warnings) surfaced at the edge of this strip.
- **Ask box (optional grounded answer, R16):** free-text question → `POST /api/ask` → answer text + evidence citation chips linking to the cited evidence units (drill into `/evidence`). With `LLM_PROFILE=off` the box renders the retrieval-only **search parity** view (evidence results, no answer). Cut-first under deadline pressure.
- Upload panel (drag + file input + keyboard path); relevant version-confirmation modal when a potential new version of an existing document is detected ("already ingested" and "needs confirmation" flows inline).
- Document detail drawer: version list, page/sheet counts, LLM/raw parse preview toggle, link to claims derived from that version.

### `/evidence` — Evidence Intelligence (operator)
- Claims table: field_key, value, scope tag (colored: product_level / supplier_lot / supplier_typical / unknown), status, source summary; filters by block/status/scope/origin.
- Claim detail: verbatim evidence passages (French shown alongside English when `text_en` exists), locator chips (page/sheet/row/cell + unit_hash), support/contradict/insufficient badges with `assessed_by`.
- Conflicts panel (competing claims for one `field_key`, e.g. mass 1.24 vs 1.42): approve-one/reject-others flow with required reason; both sides linked to history.
- Gaps panel: `[TBD]` slots, missing lot evidence, weak-evidence tags (informal HS notes).
- Completeness widget (dashboard + here): % verified of 25 fields + per-block bars + publish-gate readiness.
- Manual-claim entry form (degraded-mode path; visible always): field picker, value, scope tag, optional evidence-unit link.

### `/change` — Change Impact Center (operator)
- Change event list (document, versions, status `pending_confirmation|investigating|report_ready|resolved`, timestamps); version-confirmation action for `pending_confirmation` events.
- Investigation trace view: iteration-by-iteration tool calls (name → input → result summary) rendered from `agent_runs.trace` — the agent's thinking made visible (differentiator beat).
- Impact report card: changed values, affected claims (severity), applicability findings, uncertainties, unresolved questions, recommended actions — each row linking to its cited evidence IDs (drill into `/evidence` claim detail).
- Post-report state: claims flipped to `needs_review` (badge "auto-flagged by change agent") with re-approve path back into review.

### `/passport/{public_id}` — Buyer Passport (**public**; no auth; served for phones; media-print friendly)
- Verified fields grouped by block with values + units + disclosure chips ("supplier-typical value", "ISO 9001 — in progress", "under review").
- Completeness % + block bars + "last published" timestamp + version number; "supply gap" callouts for fields known-but-unverified.
- **Source & Gap X-Ray toggle:** reveals per-field source summaries (document name, type, page/sheet refs) only. Never evidence verbatim text, never internal file names beyond allow-listed source titles, never agent reports.
- QR visible in operator UI (downloadable PNG) — buyer page is the QR target.

## Behavior & guards

- Polling cadence ~2s on processing strips; stop on terminal status; error toasts with `ingest_error`.
- Degraded-mode parity: every operator action reachable with `LLM_PROFILE=off` and `JEV_PROFILE=rule` **or the `JEV_*` environment unset** (manual entry → approve → publish path exercised by E2E test too).
- Optimistic status updates only for terminal-safe ops (approve/reject/edit); versioning and publish flows always round-trip server-side (immutability is server-owned).
- All times UTC ISO-8601, rendered local.
- No UI call path exists into `99_Misc` or privacy-blocked files; they appear only as "excluded (privacy)" rows without content.

## API mapping

Components consume only `/api/*` from `specs/api-specification.md`; no direct DB access from the frontend. Public route `/passport/{public_id}` consumes exactly `GET /api/passport/{public_id}` (+qr.png image URL) — a single projection call, enforced server-side.
