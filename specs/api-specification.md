# Spec — API Specification

FastAPI on `:8000` (interactive docs `/docs`). Multipart uploads; JSON elsewhere; SQLAlchemy-backed. All endpoints return JSON; errors use the `{detail}` FastAPI convention.

## Baseline surface (brief §10) + extras required by phases

### Wrapper (internal)

| Method & path | Purpose |
| --- |
| `POST /api/documents/upload` | Multipart file (+optional `product_id`, `title_hint`, `same_logical_document_id`, `confirm_as_new_version`). Returns `201 {document_id, version_id}` or `{result:"already_ingested"}` or `{result:"needs_confirmation", matched_documents:[…]}`. |
| `GET /api/documents` | List documents + versions (+ingest_status, error, page_count) — document workspace + processing-activity polling. |
| `POST /api/products/{id}/process` | Enqueue in-process background ingestion worker for all queued versions. Returns `{queued_versions:[…]}` immediately (no graph run in-request). |
| `GET /api/products/{id}` | Product metadata + dashboard summary (completeness %, blocks verified/missing, open conflicts/gaps). |
| `GET /api/products/{id}/claims` | Claims list with field_key, value, scope, status, origin, evidence ids, source_version; filter by `field_key` and `status`. |
| `GET /api/search` | RAG-Jev retrieval: `?q=&product_id=&doc_type=` → fused (RRF) evidence units with provenance previews. |
| `GET /api/claims/{id}/evidence` | Linked evidence units for a claim, each as `{evidence_id, locator, verbatim_text, text_en, assessment, assessed_by, unit_hash}`. |
| `POST /api/claims` | Manual entry (degraded-mode path): `{product_id, field_key, value, evidence_scope, evidence_id?}` → claim with status `needs_review`. |
| `POST /api/claims/{id}/approve` | Human approval → `verified`. Appends status history row. |
| `POST /api/claims/{id}/reject` | Human rejection with required reason → `rejected`. |
| `POST /api/claims/{id}/edit` | Operator edit → new value + `edited_by_operator=true`, returns claim to `needs_review` (original preserved in history). |
| `GET /api/products/{id}/passport` | Internal preview: latest published snapshot + current pending-projection diff (fields that would enter/leave on next publish). |
| `POST /api/products/{id}/passport/publish` | **Human publish action** (gate check: every block ≥1 verified claim) → new immutable version. |
| `GET /api/passport/{public_id}` | **Public:** allow-listed latest published snapshot (see `specs/claim-lifecycle.md`). No internal fields, no evidence text, no agent reports (AT-015). |
| `GET /api/passport/{public_id}/qr.png` | QR PNG encoding `${PUBLIC_BASE_URL}/passport/{public_id}` (image/png, no auth, served from stable public_id; always targets the latest version). |
| `GET /api/change-events` | List change events for a product (status, versions, timestamps). |
| `GET /api/change-events/{id}` | Change-event detail: impact_report + agent_run trace stub (iteration summaries; full trace via `agent_runs.id` if needed for the Change Impact Center UI). |
| `GET /api/dashboard` | Operator landing summary (products, processing activity, open conflicts/gaps, unpublishable blocks) — convenience composition of the above. |

The list is V0-complete; a mock LLM profile exists so every endpoint is testable offline. CORS: Next.js origin allowed.

## Schemas (shapes of record)

```jsonc
// claim
{ "id":…, "product_id":…, "field_key":"net_mass_kg", "value":"1.42", "unit":"kg",
  "evidence_scope":"product_level", "status":"extracted|needs_review|verified|rejected",
  "origin":"llm|manual", "edited_by_operator":false, "extraction_meta":{…},
  "source_document_version_id":…, "evidence_ids":[…], "created_at":… }
// evidence unit
{ "id":…, "document_version_id":…, "locator_type":"page", "locator":{"page":1},
  "text":"Mass: 1.42 kg", "text_en":null, "unit_hash":"…" }
// passport public payload (verifiable against specs/claim-lifecycle.md allow-list)
{ "public_id":…, "version":…, "published_at":…,
  "manufacturer":{…}, "product":{…},
  "blocks":{ "identity":{"fields":{…}, "verified":…, "total":…}, … },
  "completeness_pct":…,
  "status_disclosures":["supplier-typical value","ISO 9001 in progress"],
  "gap_disclosures":["country_of_metal_cast: under review"] }
// publish gate failure
{ "detail":"publish gate: block Origin has no verified claim" }
```

## Response conventions

- `already_ingested`, `needs_confirmation` flows use explicit result fields, not status codes, for operator-visible outcomes.
- `approved/rejected/edited` store operator marker + timestamp, visible in claim history.
- `POST /process` does not block: status only moves via the background worker.

## Public vs internal separation (the security boundary)

- Public (no auth, URL space `/api/passport/…`): `GET /api/passport/{public_id}`, `GET /api/passport/{public_id}/qr.png`.
- Internal (dashboard; no auth in V0, but structure lives under `/api/*` distinct from public): everything else.
- Tests assert public responses never contain evidence text, internal doc markers ("DO NOT SHARE", "INTERNAL"), or agent reports (AT-015).
