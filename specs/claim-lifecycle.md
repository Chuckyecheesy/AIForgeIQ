# Spec — Claim Lifecycle

## Status machine

`extracted → needs_review → verified | rejected`

- **extracted** — created by the ingestion graph (LLM structured output, scope-tagged, evidence-linked) or by manual entry (origin=`manual`).
- **needs_review** — automatic entry/return on: insufficient evidence support; conflict with another claim; applicability **mismatch** (supplier-typical justification for a product-level slot; supplier-lot beyond scope of the product's order); weak evidence (informal HS notes vs formal source); operator edit; deterministic change-event flip (from `verified`); draft-[TBD]/gap signals.
- **verified** — **only** by human action `POST /api/claims/{id}/approve` (against the *specific* document_version a claim was extracted from or entered against). This is the only path; no LLM, agent, or tool call has it (tested — AT-016).
- **rejected** — only by human action, with a required reason; the claim + reason stay in history.

All transitions append to `claim_status_history` (append-only: claim_id, from, to, reason{code, change_event_id?, operator_reason?}, at). Statuses are never overwritten silently; decisions are never destroyed.

## Ownership rule (binding)

Deterministic services own approvals, transitions, versioning, completeness, publication, and the public projection. The Change Impact Agent **recommends**; a deterministic service applies state. Publication and approval always reduce to human action.

## Operator action semantics

- **Approve** — verify claim against its evidence links (Review UI shows verbatim passage + provenance). Recorder: operator marker + timestamp + source version.
- **Reject** — reason required (stored, displayed in audit/trace).
- **Edit** — writes a NEW amended value on the claim with `edited_by_operator=true`; the original extracted value, evidence links, and prior decisions remain; claim returns to `needs_review` and requires one explicit Approve to become `verified` — LLM output is never mistaken for an operator edit.
- **Manual entry** (degraded-mode path, origin=`manual`) — form picks `field_key`, value, scope tag; optional link to an uploaded `document_version` evidence unit via locator picker. Enters as `needs_review`.
- **Conflict resolution** — with competing claims for one `field_key`, the operator approves one and rejects the others (reason required); resolution recorded on `claim_conflicts`. `supplier_lot` claims are never conflict-comparable: a per-lot table describes different batches of one field, so its rows stay separate claims and the applicability question belongs to the change-impact report.

## Applicability (`evidence_scope`) enforcement

Every claim carries `product_level | supplier_lot | supplier_typical | unknown`.
Validation rules (deterministic, test-enforced):
1. A `supplier_typical` value may not be **approved** into a product-level assertion without an explicit lot-level/product-level corroborating unit link — else it publishes with a mandatory "supplier-typical value" disclosure (the brief's rule: a supplier's recycled % ≠ the product's %).
2. A `supplier_lot` claim referencing a lot not linked to the product's order/release records triggers a needs_review question (which lot ships?).
3. `country_of_cast`, `recycled_content`, `carbon_footprint_*` are the known applicability hotspots (typical vs lot: 30%/2.1 typical vs 26-0611 lot 0%/8.6).
4. A `supplier_lot` value reaches the public projection only with a mandatory "supplier-lot value" disclosure — a batch value is never presented as the product's composition.

## Completeness

`completeness = verified_fields / 25` (field set in `specs/requirements.md`). A field is counted once regardless of competing claims. Gap signals render the field as explicitly missing, not as zero-value noise. Completeness recomputes on every status change; displayed in dashboard widget + passport.

## Publish gate & versions

Publish is offered when **every block (Identity, Materials, Origin, Sustainability) has ≥1 verified claim**, and **no block is carried only by external research** — a regulation page is evidence about the rules, not proof of this product's value, so each block needs at least one verified claim traceable to an internal (non-`web_research`) document (D-029). The same `review.publish_gate_report` is returned by `GET /api/products/{id}` as `publish_gate` and rendered in the review/completeness view, so the operator sees every block that would be refused — and why — before pressing publish. Its per-block counts distinguish **internal** (cites a non-research document), **external-only** and **uncited** (verified claim with no evidence link — an operator assertion, never reported as internal support, D-031). `POST /api/products/{id}/passport/publish`:
1. Builds the allow-listed projection from `verified` claims only.
2. Wraps into an immutable `passport_versions.payload` (fields + values + normalized unit + source summaries [document name, type, page/sheet refs] + block completeness + overall % + status disclosures [e.g. "supplier-typical value", "in progress", open questions] + publisher/timestamp).
3. `public_id` unchanged across versions; QR encodes `${PUBLIC_BASE_URL}/passport/{public_id}`; public endpoint serves the **latest published snapshot** (AT-013/014 hold on republication).

## Change events (deterministic interplay)

New confirmed version → agent investigates → impact report → deterministic service flips affected `verified→needs_review` (append-only history, change_event_id stamped) → affected fields leave the public projection **only at the next publish** (the published snapshot already excluded pending claims: a needs_review claim was never publishable). Operator re-approves (possibly with edited value/scope) → republish (new version, same public_id/QR).

## 5-action human approval (D-026)

Every flagged discrepancy offers five actions, each writing an append-only `approval_records` audit row (activity, actor, human_name, decision, previous/proposed/final value, reason, evidence_ids, calculation_ids, claim_id):

- **accept** — approve the proposed claim (existing approve path) and accept a provisional calculation.
- **override** — replace with a manually entered value and verify in one act (previous/proposed/final recorded).
- **reject** — reject with a required reason; retained in history.
- **request_evidence** — claim stays `needs_review` with a `needs_evidence` flag; never verified.
- **defer** — claim stays `needs_review`; decision deferred with an audit row.

`request_evidence` and `defer` never move a claim to `verified`. The actor guard rejects agent/llm/model/ai/bot actors (403) on both claim and calculation approval.

## Disclosure classes (D-026, public projection)

Each public field carries a `disclosure_classes` value ∈ `verified | supplier-declared | estimated | unknown`: `verified` = a product-level verified claim; `supplier-declared` = a verified `supplier_typical`/`supplier_lot` claim; `estimated` = a calculated value (e.g. `carbon_footprint_per_part`); `unknown` = not verified. Internal calculation results (`material_purchase_cost`, `sourcing_by_country_pct`) are never public.

## Calculation approval (D-026)

A calculation whose inputs are all verified and whose validation passes is auto-approved (`approved_by=system:deterministic`); otherwise it is `provisional`/`conflict` and needs a human `accept` via `POST /api/calculations/{id}/approve`. The passport reads only `approved` calculations, so the latest calculation is never confused with the latest approved one.

## Public projection (allow-list)

`GET /api/passport/{public_id}` returns only fields with status `verified` at publish time, their source *summaries* (document names/types/page refs), block/overall completeness, publication timestamp, and explicit status disclosures. Never returned: full evidence passages, internal documents, agent reports, internal-note markers, PII (tested — AT-015).

Source summaries are shape `sources[field_key] = [{title, doc_type, refs: ["p.1" | "sheet <name>" | "row <n>" | "chunk <n>"], host?}]`, deduplicated per claim link. They are built at publish time from the claim's evidence links and skip any document that is parked, judged `internal`/`noise`/`privacy_blocked`, or whose title carries an internal-note marker — the X-Ray names *where* a value came from, it never quotes what the passage said.
