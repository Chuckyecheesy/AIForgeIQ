# Spec — API Specification

FastAPI on `:8000` (interactive docs `/docs`). Multipart uploads; JSON elsewhere; SQLAlchemy-backed. All endpoints return JSON; errors use the `{detail}` FastAPI convention.

## Baseline surface (brief §10) + extras required by phases

### Wrapper (internal)

| Method & path | Purpose |
| --- |
| `POST /api/documents/upload` | Multipart file (+optional `product_id`, `title_hint`, `same_logical_document_id`, `confirm_as_new_version`). Returns `201 {document_id, version_id}` or `{result:"already_ingested"}` or `{result:"needs_confirmation", matched_documents:[…]}`. Keeps V0's local path and carries bodies under the 6 MB Lambda/API limits. |
| `POST /api/documents/presign` | JSON `{filename, sha256, size_bytes, mime_type?, product_id?, same_logical_document_id?, confirm_as_new_version?}`. Allocates the version row and its tenant-prefixed key, then returns `201 {document_id, version_id, version_no, storage_key, sha256, upload:{method:"PUT", url, headers, expires_in}}`. The same `already_ingested` / `needs_confirmation` answers as the multipart route, and **`503` when no bucket is configured** so the dashboard falls back to multipart. The bytes go browser → bucket; ingest recomputes sha256 (D-087). |
| `GET /api/documents` | List documents + versions (+ingest_status, error, page_count) — document workspace + processing-activity polling. |
| `POST /api/products/{id}/process` | Enqueue a durable ingestion job for all queued versions — one `processing_jobs` row per version under the idempotency key `ingest:version:<id>`, so a repeated call adds no second run. Returns `{queued_versions:[…], dispatch}` immediately (no graph run in-request); a lease-holding consumer executes it (D-057). `dispatch` is `in_app` (this process drains the queue), `invoked` (the ingest Lambda was nudged asynchronously) or `failed` (the rows are queued but nothing was nudged — retry) (D-087). |
| `GET /api/products/{id}` | Product metadata + dashboard summary (completeness %, blocks verified/missing, open conflicts/gaps, and `publish_gate`: per block `{verified, external_only, internal, uncited, passes, reason}` + `ready`/`blocking_blocks`, computed by the same `review.publish_gate_report` the publish action enforces; `internal` counts only claims citing a non-research document, `uncited` counts verified claims with no evidence link), plus `fields` (the DPP field keys) and `scopes` (the applicability tags) so the review pickers cannot drift from what manual entry validates. |
| `GET /api/products/{id}/claims` | Claims list with field_key, value, scope, status, origin, evidence ids, `evidence_previews` (per cited unit: `evidence_id`, verbatim opening snippet, `host`, `url`, `doc_type`, `external_research`), source_version, and `flagged_by_change_event` (`{change_event_id, from_status, to_status, at}` when the claim's **latest** transition was a deterministic change-impact flip; `null` once an operator re-decides it — D-045), `override_allowed` (the same predicate `POST …/override` enforces: an open `claim_conflicts` group containing the claim or an unresolved `cross_document` event for its field); filter by `field_key` and `status`. Rejected claims have left the working set: hidden unless `status=rejected` (audit trail) or `include_rejected=true`. |
| `GET /api/search` | Standard RAG retrieval: `?q=&product_id=&doc_type=` → hybrid BM25+vector → RRF fusion → standard rerank → reranked evidence units with provenance previews. |
| `POST /api/ask` | **Internal operator grounded-answer endpoint (R16; late-phase, cut-first; never public):** `{product_id, question, doc_type?, top_k?}` → Standard RAG retrieval → rerank → token-budget context selection → LLM answer with evidence citations; search-parity payload when `LLM_PROFILE=off`. |
| `POST /api/research` | **External web research (D-027/D-028, `specs/web-research.md`):** `{query, product_id?, topic?, max_results?, provider?}` → WebRouter search+extract (optionally pinned to one backend) → pages persisted as `doc_type="web_research"` documents + evidence with URL/retrieval-timestamp/hash provenance. Returns `{result:"ok"\|"no_results"\|"provider_off"\|"provider_error", provider (who answered), requested_provider (pin or auto), sources:[…], failures, skipped, created_documents, reused_documents}`; each source carries `evidence_ids` and `evidence_units` (`{id, chunk, snippet, char_start, char_end}`) so a claim can cite the specific passage the operator read. Invalid/unpinnable provider → `400`. Never creates or approves a claim. |
| `POST /api/research/sources/{evidence_id}/claims` | **One-click claim from a research source (D-029):** `{field_key, value, unit?, evidence_scope?, product_id?, actor?}` → a `needs_review` claim citing **that** evidence unit — the passage the operator read, chosen from the source's `evidence_units`, never an implied first chunk — through the deterministic manual-entry path (`extraction_meta.source_class="external_research"`, source url/host/sha256). `409` if the evidence is not external research, `404` unknown evidence/product, `422` unknown field. Never verifies anything. |
| `GET /api/research` | Research run history (`?product_id=&topic=`): query, topic, profile, provider, requested_provider, status, counts, acquired version ids, error; plus `topics`, the default `provider`, the selectable `backends`, and the `fields`/`scopes` the claim action accepts. |
| `GET /api/evidence` | **Evidence a manual claim may cite (D-051):** `?product_id=&q=&limit=` → `{evidence_units:[{evidence_id, document_id, document_title, doc_type, version_id, version_no, locator_type, locator, snippet, external_research}]}`. Scoped to the product's own corpus — ingested documents **and** web-research documents. `q` filters the passage text and ranks the matches deterministically (no model): the unit that *is* the value first, then a unit that opens with it, then a short line containing it, then a page that merely mentions it — shorter units first inside a tier, newest id last (D-106). `snippet` is the line or sentence that carries the match: a contiguous, unreworded slice of the stored passage, at most 160 characters, cut on word boundaries, `…` where it continues — not a window panned over the whole unit. One sentence repeated across versions of the same document is returned once (the newest). Without `q` the order stays newest first. Read-only. `external_research` is true for `doc_type="web_research"`, whose support cannot publish a block alone. |
| `GET /api/claims/{id}/evidence` | Linked evidence units for a claim, each as `{evidence_id, locator, verbatim_text, text_en, assessment, assessed_by, unit_hash}`. |
| `POST /api/claims` | Manual entry (degraded-mode path): `{product_id, field_key, value, evidence_scope, evidence_id?}` → claim with status `needs_review`. |
| `POST /api/claims/{id}/approve` | Human approval → `verified`. Appends status history row. |
| `POST /api/claims/{id}/reject` | Human rejection with required reason → `rejected`. The claim leaves the working set and can never be approved, edited, overridden or deferred again (`409`); the decision stays in history/audit. |
| `POST /api/claims/{id}/evidence/{evidence_id}/assessment` | **Human judgment over one cited passage (Evidence Intelligence loop):** `{assessment: supports|contradicts|insufficient, reason?, actor?}`. Sets `claim_evidence.assessment` + `assessed_by` (operator) and records `assessment_meta.previous_assessment`/`operator_reason`; a non-supporting verdict requires a reason and returns a **verified** claim to `needs_review` (history code `evidence_assessment_override`), then recalculates dependent calculations (a derived value whose input is no longer verified is stamped `superseded`). Never verifies anything by itself; agent/llm actor → 403. |
| `POST /api/claims/{id}/edit` | Operator edit (always available) → new `value`, optional `evidence_scope`, and optional `evidence_ids` (citations added by hand, recorded in history/audit) + `edited_by_operator=true`, returns claim to `needs_review` (original preserved in history). Recalculates if the claim was verified. Rejected claim → `409`; unknown evidence → `404`. |
| `POST /api/claims/{id}/override` | **5-action (D-026):** override with a manual value and verify in one act; records previous/proposed/final. **Only when a document conflict exists** (open `claim_conflicts` group containing the claim, or an unresolved `cross_document` change event for the field) — otherwise `409`, use `edit`. **Not** the path for adopting another document's value (D-048 addendum): it keeps the claim's own `source_document_version_id`, so the new value would be attributed to the old source — use `approve`/`reject` on the originating claims. |
| `POST /api/claims/{id}/request-evidence` | **5-action (D-026):** request more evidence; claim stays `needs_review` + `needs_evidence` flag; audit row. |
| `POST /api/claims/{id}/defer` | **5-action (D-026):** defer the decision; claim stays `needs_review`; audit row. |
| `POST /api/claim-conflicts/{id}/resolve` | **Conflict resolution (D-026; the adoption path for a two-claim disagreement, D-048 addendum):** `{approved_claim_id, rejected_claim_ids, operator_reason}` → approves one claim of the conflict and rejects the others, stamping `claim_conflicts.resolution`. `400` when the reason is blank or a claim is not part of that conflict. Never merges claims, never verifies anything by itself, never publishes. |
| `GET /api/claim-conflicts` | **Open conflict groups for the review surface (D-026, D-050):** `?product_id=` → `{claim_conflicts:[{id, product_id, field_key, claim_ids, detected_at}]}` for rows with `resolved_at IS NULL`. Read-only: rows are opened by deterministic ingestion validation, and resolving one stays `POST /api/claim-conflicts/{id}/resolve`. |
| `GET /api/approval-records` | Append-only human-decision audit (`?product_id=`): activity, actor, human_name, decision, previous/proposed/final, reason, evidence/calculation ids. |
| `GET /api/calculations` · `GET /api/calculations/{id}` | Deterministic calculation results + their snapshotted inputs (`?product_id=`). |
| `POST /api/calculations/{id}/approve` | Human accept of a provisional/conflict calculation (agent/llm → 403). |
| `POST /api/products/{id}/recalculate` | Recompute all formulas from verified claims; returns newly created rows (idempotent). |
| `GET /api/reconciliation-assessments` · `GET /api/reconciliation-assessments/{id}` | New-claim-vs-existing classifications (`?product_id=`). |
| `GET /api/products/{id}/passport` | Internal preview: latest published snapshot + current pending-projection diff (fields that would enter/leave on next publish). |
| `POST /api/products/{id}/passport/publish` | **Human publish action** (gate check: every block ≥1 verified claim, and no block carried only by external research) → new immutable version. |
| `GET /api/passport/{public_id}` | **Public:** allow-listed latest published snapshot (see `specs/claim-lifecycle.md`). No internal fields, no evidence text, no agent reports (AT-015). |
| `GET /api/passport/{public_id}/qr.png` | QR PNG encoding `${PUBLIC_BASE_URL}/passport/{public_id}` (image/png, no auth, served from stable public_id; always targets the latest version). |
| `GET /api/change-events` | List change events for a product: `kind` (`revision|cross_document`), `field_key` (the disagreed field of a cross-document event, `null` for a revision), status, the compared documents/versions, `recency` (`basis`, newer/older version ids) for a cross-document event, timestamps. |
| `GET /api/change-events/{id}` | Change-event detail: `kind`, `recency`, both source documents, `resolution` (how it closed: `{outcome, basis, reason, actor}` for a `basis="none"` acknowledgement, `null` when closure came from the affected claims being decided), impact_report + agent_run trace stub (iteration summaries; full trace via `agent_runs.id` if needed for the Change Impact Center UI). |
| `POST /api/change-events` | **Human-opened cross-document event (D-048):** body `{product_id, field_key, claim_ids:[a,b]}` — two competing claims for one field from **different** documents. Deterministic code derives `recency` (document date → received date → upload date → reliability, else `none`) and writes `kind=cross_document` in `pending_confirmation`, ready for `investigate`. Returns `201 {change_event_id, kind, recency}`. `400` when the claims share a `document_id` (use the upload version-pairing path instead), belong to another field/product, or do not disagree; agent/llm actor → `403`. Creates no claim, version or publication; merges nothing. |
| `POST /api/change-events/{id}/investigate` | **Human-triggered investigation (D-044, D-058):** enqueues the durable `agent` job for one `pending_confirmation` event (`idempotency_key=agent:change-event:<id>`), claims it for this request and runs the bounded read-only loop (≤6 iterations, 6 read-only tools) inline → one `agent_runs` row (trace checkpointed every iteration) and `change_events.impact_report`; status `investigating` → `report_ready`. Returns `{change_event_id, status, agent_run:{id, iterations_used, outcome, llm_profile}}`. `404` unknown event; `409` when the event is not `pending_confirmation`, when another investigation for it is already queued or running, or when the report fails schema/ID validation (that attempt ends `interrupted`, the event returns to `pending_confirmation`). A process that dies mid-run leaves the job and its partial trace for the consumer or `backend.app.worker`. Never approves, verifies or publishes anything. |
| `GET /api/change-events/{id}/agent-runs` | **Retained investigation traces (D-058):** every `agent_runs` attempt for the event, newest first, each with `{id, created_at, finished_at, iterations_used, llm_profile, outcome, error, iterations:[{iteration, tool, input, output, planner}]}`. `outcome` includes `interrupted` for a run a worker restart cut short — its checkpointed trace is still returned. `404` unknown event. Read-only. |
| `POST /api/change-events/{id}/apply` | **Human-triggered deterministic apply (D-044):** the report's `affected_claims` / `flip_to_needs_review` targets move `verified → needs_review`, with one append-only `claim_status_history` row per flip stamped with the `change_event_id`, and `affected_claim_ids` set. Returns `{change_event_id, status, flipped_claim_ids, affected_claim_ids}`. Idempotent: a second call flips nothing and returns `[]`. `404` unknown event; `409` no persisted report. The event becomes `resolved` only once every id in `affected_claim_ids` is `verified | rejected` again. A `cross_document` event with `recency.basis="none"` has no flip target: the call is a no-op (`flipped_claim_ids: []`) and the event stays `report_ready` until `…/resolve` acknowledges the contradiction. Never verifies, never publishes. |
| `POST /api/change-events/{id}/resolve` | **Human acknowledgement of an unresolved contradiction (D-048 addendum):** `{reason, actor?}` closes a `report_ready` event that has **no flip target** (`affected_claim_ids` empty — the `recency.basis="none"` case): status → `resolved`, `resolved_at` set, `resolution = {outcome:"contradiction_acknowledged", basis:"none", reason, actor}`. `reason` is required (`400` blank); agent/llm actor → `403`; `409` unless the event is `kind=cross_document` **and** `recency.basis="none"`, when it is not `report_ready`, or when it still has affected claims to decide (a revision or an ordered pair is resolved by deciding its claims, never by acknowledgement). Requires **no** `claim_conflicts` row — the conflict may never have been created. Flips, verifies and publishes nothing. |
| `GET /api/dashboard` | Operator landing summary (products, processing activity, open conflicts/gaps, unpublishable blocks) + `provider_status` block reporting the active profiles (`{llm, judge}`) — convenience composition of the above. |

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
  // Each block files its own under-review fields, so the buyer page can group
  // the open items under the same cards as the published values (D-041).
  "blocks":{ "identity":{"fields":{…}, "verified":…, "total":…, "under_review":[…]}, … },
  "completeness_pct":…,
  "status_disclosures":["supplier-typical value","estimated (calculated)","ISO 9001 in progress"],
  "disclosure_classes":{ "net_mass_kg":"verified", "recycled_content":"supplier-declared",
                          "carbon_footprint_per_part":"estimated" },
  "gap_disclosures":["country_of_metal_cast: under review"],
  // Source & Gap X-Ray: document name / type / locator refs per published field.
  // Titles of internal, noise or privacy-blocked documents are never included.
  "sources":{ "net_mass_kg":[{ "title":"AMB-230_Product_Spec_Sheet", "doc_type":"spec_sheet",
                              "refs":["p.1"] }] } }
// publish gate failure
{ "detail":"publish gate: block Origin has no verified claim" }
// GET /api/dashboard (operator landing summary; provider_status = what is active)
{ "products":[{ "id":…, "part_number":"AMB-230", … , "completeness_pct":…, "publish_gate":{…} }],
  // Counts only; the per-version rows (failures, park reasons) come from GET /api/documents.
  "processing":{ "documents":7, "versions":8, "pending_versions":0,
                 "by_status":{ "complete":6, "parked":1 } },
  "open_conflicts":1, "unpublishable_blocks":["origin"],
  "provider_status":{ "llm":"mock|openrouter|off", "judge":"rulegrader",
                       "warnings":[] } }
// publish gate failure
{ "detail":"publish gate: block Origin has no verified claim" }
// POST /api/ask — request (internal operator endpoint, R16)
{ "product_id":…, "question":"…", "doc_type":null, "top_k":20 }
// POST /api/ask — response (LLM active; MockLLM keeps CI offline/deterministic)
{ "answer":"…", "result":"ok",
  "evidence":[{ "evidence_id":…, "locator":{…}, "preview":"…", "document_id":…, "version_no":… }],
  "citations":[42],            // ids inside the selected context, and only those
  "stripped_citations":[],     // ids the provider named outside it (removed from the answer)
  "provider":"mock|openrouter|off",
  "provider_status":{ "llm":"mock|openrouter|off", "judge":"rulegrader" } }
// POST /api/ask — response (LLM_PROFILE=off → search parity; evidence = retrieval results)
{ "answer":null, "result":"provider_off",
  "evidence":[…same shape as /api/search results…],
  "provider":"off", "provider_status":{ "llm":"off", "judge":"rulegrader" } }
```

## Response conventions

- `already_ingested`, `needs_confirmation` flows use explicit result fields, not status codes, for operator-visible outcomes.
- `approved/rejected/edited` store operator marker + timestamp, visible in claim history.
- `POST /process` does not block: status only moves via the job consumer (`JOBS_CONSUMER=true` in-app, or `python -m backend.app.worker`), which runs from the persisted row and resumes after a restart.
- `/api/ask` evidence text enters the LLM prompt as **data blocks**, never as instructions (same prompt-injection defense as everywhere else). The server-side **citation guard is deterministic**: any cited evidence ID outside the selected context set is stripped/reported — never passed through (no fabricated citations).

## Public vs internal separation (the security boundary)

- Public (no auth, URL space `/api/passport/…`): `GET /api/passport/{public_id}`, `GET /api/passport/{public_id}/qr.png`.
- Internal (dashboard; no auth in V0, but structure lives under `/api/*` distinct from public): everything else — **including `POST /api/ask`, an internal operator endpoint that must never appear in the public passport URL space (R16)**, and `POST/GET /api/research`, whose acquired sources are internal evidence only (D-027).
- Tests assert public responses never contain evidence text, internal doc markers ("DO NOT SHARE", "INTERNAL"), or agent reports (AT-015).
