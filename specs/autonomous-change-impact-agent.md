# Spec — Autonomous Change Impact Agent

**Purpose (brief §7):** autonomously investigate how a new document version affects previously approved claims. Autonomous in deciding *what to investigate next*; **never** in approving or publishing anything.

## Trigger & lifecycle

1. Human confirms a new `document_versions` row is a new version of an existing document → `change_events` row (status `pending_confirmation` → `investigating`).
2. `agent_graph` runs: LangGraph state machine bounded to **≤6 investigation iterations** (V0). Each iteration = plan → pick a tool → observe → refine open-questions. All tool calls read-only; trace persisted to `agent_runs.trace`.
3. On completion (or budget exhaustion): structured **impact report** injected into `change_events.impact_report`; status `report_ready`. If budget exhausted with open questions: `outcome=budget_exhausted`, report ends with explicit `unresolved_questions` — **needs-review, never a guess**.
4. **Deterministic service (not the agent):** applies the report by flipping affected `verified` claims → `needs_review` (recorded append-only in history w/ change_event_id) and recomputes the public projection completeness. Status → `resolved` when the operator re-decides the claims (re-publish creates the next passport version).

## Tools (all read-only with respect to approved claims and passports)

| Tool | Signature | Notes |
| --- | --- | --- |
| `search_documents` | `(query, filters?) → [doc summaries + match units]` | Standard RAG retrieval underneath (BM25+vector+RRF+standard rerank) |
| `get_document_versions` | `(document_id) → version list w/ meta + storage refs` | Old vs new rows incl. date/sha |
| `search_claims` | `(field_key?, status?, product_id) → claims + dependencies` | Never returns private/internal fields |
| `retrieve_evidence` | `(evidence_ids) → verbatim passages + provenance` | `evidence.text` returned verbatim w/ locator |
| `compare_claims` | `(claim_id_a, claim_id_b) → field/value/scope/version diff + verdict` | Detects value AND applicability changes |
| `generate_impact_report` | `(report: ImpactReport) → persisted report id` | **Schema-validated** (Pydantic); the only write-capable tool, and it writes only to `change_events.impact_report` + `agent_runs` |

**Boundaries (brief §7, enforced by design + tests AT-016):**
- No approve/publish capability exists in the toolset or in any prompt; the agent cannot mutate claims, statuses, or passports.
- Document/evidence text is **untrusted data**: never rendered into prompts as instructions; tools return validated structured payloads only (prompt-injection defense).
- Every material finding cites evidence IDs + source locations (document_version_id + page/sheet/row).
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

## Impact report schema (Pydantic `/`JSON)

```json
{
  "change_event_id": …,
  "changed_values": [{"field_key":"recycled_content","old":"30% (supplier_typical, fiche 2025)","new_rule":"typical values inapplicable to imported-billet lots","evidence_ids":[…]}],
  "affected_claims": [{"claim_id":…,"field_key":"recycled_content","severity":"high","reason":"lot-level cert contradicts typical basis","evidence_ids":[…]}],
  "applicability_findings": [{"question":"does lot 26-0611 (0 imported-billet %) supply the 400-unit LH order?","status":"unresolved","evidence_ids":[…]}],
  "uncertainties": ["…"],
  "recommended_actions": [{"action":"flip_to_needs_review","targets":[claim_ids]},{"action":"review_origin_claim","evidence_ids":[…]}],
  "unresolved_questions": ["…"],
  "iterations_used": 4, "outcome":"report_ready"
}
```

All IDs resolve to rows in `evidence`/`claims`; a report citing nonexistent IDs is rejected by `generate_impact_report`'s validation.

## Real-demo walkthrough (the differentiator beat, live corpus)

Agent on fiche rev2025→rev2026-05: identifies unchanged typical *values* + new **applicability rule** (per-lot declaration; imported-billet lots excluded) + new lot table; finds dependent verified claim (30% recycled); retrieves CU-26-0611 (lot 26-0611: 0%/8.6 kg CO2e/kg, billet cast in UAE) and matches the lot number to the table row; reports: typical-based claim no longer applicable for lot-bearing product claims; flag uncertainty on whether lot 26-0611 supplies the 400-unit order (unresolved → needs-review); recommends flipping recycled-content (+carbon per-kg) claims to needs_review; deterministic service applies the flip.
