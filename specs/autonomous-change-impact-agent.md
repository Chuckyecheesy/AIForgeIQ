# Spec — Autonomous Change Impact Agent

**Purpose (brief §7):** autonomously investigate how newer evidence affects previously approved claims — whether the evidence is a new version of a document, or a different document that disagrees and is newer (D-048). Autonomous in deciding *what to investigate next*; **never** in approving or publishing anything.

## Trigger kinds (D-048)

A change event answers one question — *what does newer evidence do to a verified claim?* — and newer evidence arrives in two shapes. Both use the same investigation loop, the same report schema and the same deterministic flip; they differ only in what is being compared and in who may open the event.

| Kind | Pair compared | Opened by | `old_version_id` / `new_version_id` |
| --- | --- | --- | --- |
| `revision` | two versions of **one** logical document (same `document_id`) | human confirms the version pairing at upload (`specs/document-ingestion.md`) | the superseded version / the revised version |
| `cross_document` | versions of **two different** documents (different `document_id`s) that state different values for the same product + `field_key` | deterministic ingestion pass when the disagreement affects a `verified` claim; otherwise the operator opens one explicitly (`POST /api/change-events`) | the version whose claim is displaced / the version that is deterministically newer |

`cross_document` exists because the corpus's most consequential disagreement is not a revision: `AMB_Series_Product_Overview.pdf` (published 2026-03-01) advertises a "100% North American supply chain", while mill certificate `CU-26-0611` (issued 2026-05-24) records billet cast in the UAE for the lot actually ordered. Two documents, one product, one field, different dates — no file was edited. Leaving that only as an ordinary conflict hid the mechanism; recording it as a revision would be a lie about provenance.

**Not a cross-document change.** Different `supplier_lot` rows for one field are different batches, not competing statements about one subject (`specs/claim-lifecycle.md`): they stay separate claims and their applicability question belongs to the report, not to a supersession. And two versions of the same document never become `cross_document` — that is the `revision` path, human-confirmed. A cross-document event merges nothing: no document, version or claim is joined, rewritten or deleted.

## Deterministic recency (never the agent's call)

Which source is newer is decided in plain Python before the agent runs, and persisted on the event (`change_events.recency`, `specs/database-schema.md`):

1. **Document dates.** `document_versions.doc_creation_date` (the date the document itself states — revision/publication/issue date) → else `doc_received_date` → else `uploaded_at`. The first comparable pair that differs decides; `recency.basis ∈ document_date | received_date | upload_date`.
2. **Reliability, only when the dates tie or are missing.** `certificate`/`mill_certificate` > `invoice`/`spec`/`spec_sheet`/`drawing` > `bom`/`packing_slip`/`supplier_declaration` > `email` > `draft`/`note` — the rank `backend/app/reconciliation.py` already applies, persisted as `recency.basis="reliability"`.
3. **Otherwise no ordering.** `recency.basis="none"`, `newer_version_id = null`. The event is still investigated (two documents do disagree), but nothing is called newer: the report must carry `unresolved_questions` and must not recommend replacing one value with the other.

Arrival order never decides recency: re-uploading an older document after a newer one is already ingested still yields the same ordering. `upload_date` compares **calendar days**, not timestamps — ingest order within a day is arrival order and never decides — so two undated, same-type documents ingested the same day have no ordering (`basis="none"`), a genuinely reachable state. `upload_date` is the weak last resort, so a report on that basis must say the ordering rests on ingest order.

The agent receives the ordering as input. It may explain it; it may not overturn it. Report validation rejects a report whose `source_pair.recency_basis` differs from the persisted `recency.basis`, or whose `changed_values` cite only one of the two documents.

A newer document **proposes**; it does not approve. The flip moves the older **verified** claim to `needs_review`; the newer document's claim stays `needs_review` for a human. The published snapshot keeps serving until the operator re-approves and republishes.

**Adopting the newer value is a claim decision, not an override.** Going with the newer document means approving **its own claim** (`POST /api/claims/{id}/approve`; its evidence is already attached) and rejecting the superseded one with a reason — or both in one call through `POST /api/claim-conflicts/{id}/resolve`. `override` must not be used for this: it edits the value in place and keeps the claim's `source_document_version_id`, so the newer document's number would be published as if the **older** document had stated it. `override` remains the action for a value the operator types against a claim whose source is already correct. The event is `resolved` only when every id in `affected_claim_ids` is `verified | rejected` again; approving the newer claim does not by itself close it.

## Trigger & lifecycle

1. An event is opened for one of the two trigger kinds above → `change_events` row carrying `kind` and `recency` (status `pending_confirmation` → `investigating`). `pending_confirmation` keeps its name for compatibility and means *recorded, investigation not yet run*; for `revision` it also records that the human confirmed the pairing at upload (D-044).
2. `agent_graph` runs: a LangGraph `StateGraph` (`plan → act → … → report`, compiled in `backend/app/agent/graph.py`) bounded to **≤6 investigation iterations** (V0; hand-written in V0 under D-045, LangGraph since D-100). Each iteration = plan → pick a tool → observe → refine open-questions. All tool calls read-only; the report is a fixed final node and never a planner choice; trace persisted to `agent_runs.trace`.
3. On completion (or budget exhaustion): structured **impact report** injected into `change_events.impact_report`; status `report_ready`. If budget exhausted with open questions: `outcome=budget_exhausted`, report ends with explicit `unresolved_questions` — **needs-review, never a guess**.
4. **Deterministic service (not the agent):** applies the report by flipping affected `verified` claims → `needs_review` (recorded append-only in history w/ change_event_id) and recomputes the public projection completeness. Status → `resolved` when the operator re-decides **every** affected claim — approve the newer document's own claim, reject the superseded one — not merely one of them (re-publish creates the next passport version). With `recency.basis="none"` the report carries no flip target, `apply` flips nothing, and the event stays `report_ready` until the operator acknowledges the contradiction (`POST /api/change-events/{id}/resolve`, reason required) — a route that needs no `claim_conflicts` row.

## Tools (all read-only with respect to approved claims and passports)

| Tool | Signature | Notes |
| --- | --- | --- |
| `search_documents` | `(query, filters?) → [doc summaries + match units]` | Standard RAG retrieval underneath (BM25+vector+RRF+standard rerank) |
| `get_document_versions` | `(document_id) → version list w/ meta + storage refs` | Takes a `document_id`, so a `cross_document` event reads both sides; old vs new rows incl. date/sha |
| `search_claims` | `(field_key?, status?, product_id) → claims + dependencies` | Never returns private/internal fields; returns competing claims from other documents for the same field |
| `retrieve_evidence` | `(evidence_ids) → verbatim passages + provenance` | `evidence.text` returned verbatim w/ locator |
| `compare_claims` | `(claim_id_a, claim_id_b) → field/value/scope/version diff + verdict` | Detects value AND applicability changes; the two claims may come from different documents |
| `generate_impact_report` | `(report: ImpactReport) → persisted report id` | **Schema-validated** (Pydantic); the only write-capable tool, and it writes only to `change_events.impact_report` + `agent_runs` |

**Boundaries (brief §7, enforced by design + tests AT-016):**
- No approve/publish capability exists in the toolset or in any prompt; the agent cannot mutate claims, statuses, or passports.
- Document/evidence text is **untrusted data**: never rendered into prompts as instructions; tools return validated structured payloads only (prompt-injection defense).
- Every material finding cites evidence IDs + source locations (document_version_id + page/sheet/row); for `cross_document` the changed value must cite a unit from **each** document.
- Recency is given, not derived: the toolset can read versions and dates but has no tool that declares one document newer.
- Insufficient evidence → explicit unresolved questions → recommendation to review; no fabricated claims (brief AT-011).

## Who chooses the next tool (D-045)

`backend/app/agent/planner.py` supplies the plan; the loop executes it. The rule
policy (`RulePlanner`: versions → claims → evidence) runs whenever no model is
configured (`LLM_PROFILE=mock|off`), so the demo and the whole test suite stay
offline and reproducible (R15). Under `LLM_PROFILE=openrouter` a model planner picks
the next read-only tool from the table above and sees counts and ids, never
passages; its choice is validated — a tool outside the read set, a redirected
document, or a transport/schema failure falls back to the rule policy.
`generate_impact_report` is never a planner choice: the loop always performs it as
its final iteration, so no plan can place a write mid-run. A step that raises is
recorded in the trace as an error and the investigation continues, because a bad
read is information, not a failure to hide.

## Durability (AT-019, D-058)

The investigation is durable work, not request-local state.
`POST /api/change-events/{id}/investigate` enqueues one `processing_jobs` row
(`kind='agent'`, key `agent:change-event:<id>`), claims it and runs the loop inline, so the
response stays synchronous while the row outlives the process. `agent_runs.trace` is
checkpointed after every iteration; if the worker dies, the claim expires, the job is
reclaimed, and the retry closes the abandoned run as `outcome='interrupted'` with its
partial trace intact before opening a new one. Every attempt is readable at
`GET /api/change-events/{id}/agent-runs`, and `GET /api/change-events/{id}` lists them as
summaries beside the latest `agent_run`. A retry replans from the start: the reads are
deterministic and the budget is six iterations, so resuming mid-loop buys nothing.
Durability never widens authority — the agent still writes only its trace and the report,
and `apply` remains the deterministic step that moves a claim.

## Impact report schema (Pydantic `/`JSON)

```json
{
  "change_event_id": …,
  "kind": "revision|cross_document",
  "source_pair": {
    "newer": {"document_version_id":…, "document_id":…, "title":"Certificat_usine_CU-26-0611.pdf", "date":"2026-05-24"},
    "older": {"document_version_id":…, "document_id":…, "title":"AMB_Series_Product_Overview.pdf", "date":"2026-03-01"},
    "recency_basis": "document_date"
  },
  "changed_values": [{"field_key":"recycled_content","old":"30% (supplier_typical, fiche 2025)","new_rule":"typical values inapplicable to imported-billet lots","evidence_ids":[…]}],
  "affected_claims": [{"claim_id":…,"field_key":"recycled_content","severity":"high","reason":"lot-level cert contradicts typical basis","evidence_ids":[…]}],
  "applicability_findings": [{"question":"does lot 26-0611 (0 imported-billet %) supply the 400-unit LH order?","status":"unresolved","evidence_ids":[…]}],
  "uncertainties": ["…"],
  "recommended_actions": [{"action":"flip_to_needs_review","targets":[claim_ids]},{"action":"review_origin_claim","evidence_ids":[…]}],
  "unresolved_questions": ["…"],
  "iterations_used": 4, "outcome":"report_ready"
}
```

All IDs resolve to rows in `evidence`/`claims`; a report citing nonexistent IDs is rejected by `generate_impact_report`'s validation. `kind` must equal the event's kind; `source_pair.recency_basis` must equal the persisted `recency.basis` (`none` ⇒ `newer`/`older` are the two documents but neither is called newer, and `unresolved_questions` must be non-empty); `changed_values[].evidence_ids` must span both documents.

## Real-demo walkthrough — cross-document (D-048)

Operator opens a cross-document investigation on the origin disagreement: the product overview (published 2026-03-01) states a North American supply chain and Québec aluminium, while `CU-26-0611` (lot 26-0611, issued 2026-05-24) records billet **cast in the UAE**. Different documents, same product and origin fields, no revision. Deterministic recency = `document_date` (2026-05-24 > 2026-03-01). The agent retrieves both documents' passages, names the verified claim(s) the lot contradicts, reports the applicability question — which lot supplies the 400-unit order — as unresolved, and recommends review. The flip returns the older verified value to `needs_review`; the cert's lot-level 0 % claim still needs a human before it can be published. Adoption is recorded on the claims: approve the cert's claim (its evidence already attached), reject the overview's superseded claim with a reason — or do both in one `resolve` call — and only then does the event read `resolved`. Nothing is overridden onto the older claim and nothing is merged. The broad origin wording never reaches the passport.

## Real-demo walkthrough — revision (the differentiator beat, live corpus)

Agent on fiche rev2025→rev2026-05: identifies unchanged typical *values* + new **applicability rule** (per-lot declaration; imported-billet lots excluded) + new lot table; finds dependent verified claim (30% recycled); retrieves CU-26-0611 (lot 26-0611: 0%/8.6 kg CO2e/kg, billet cast in UAE) and matches the lot number to the table row; reports: typical-based claim no longer applicable for lot-bearing product claims; flag uncertainty on whether lot 26-0611 supplies the 400-unit order (unresolved → needs-review); recommends flipping recycled-content (+carbon per-kg) claims to needs_review; deterministic service applies the flip.
