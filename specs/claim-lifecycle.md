# Spec — Claim Lifecycle

## Status machine

`extracted → needs_review → verified | rejected`

- **extracted** — created by the ingestion graph (LLM structured output, scope-tagged, evidence-linked) or by manual entry (origin=`manual`).
- **needs_review** — automatic entry/return on: insufficient evidence support; conflict with another claim; applicability **mismatch** (supplier-typical justification for a product-level slot; supplier-lot beyond scope of the product's order); weak evidence (informal HS notes vs formal source); operator edit; deterministic change-event flip (from `verified`); draft-[TBD]/gap signals.
- **verified** — **only** by human action `POST /api/claims/{id}/approve` (against the *specific* document_version a claim was extracted from or entered against). This is the only path; no LLM, agent, or tool call has it (tested — AT-016).
- **rejected** — only by human action, with a required reason. A rejected claim **leaves the operator working set**: the claims list hides it (readable with `status=rejected` for the audit trail), and approve/edit/override/request-evidence/defer all return `409` — it can never be revived. It is never published, the claim + reason stay in history, and a replacement is a new claim.

All transitions append to `claim_status_history` (append-only: claim_id, from, to, reason{code, change_event_id?, operator_reason?}, at). Statuses are never overwritten silently; decisions are never destroyed.

## Ownership rule (binding)

Deterministic services own approvals, transitions, versioning, completeness, publication, and the public projection. The Change Impact Agent **recommends**; a deterministic service applies state. Publication and approval always reduce to human action.

## Operator action semantics

- **Approve** — verify claim against its evidence links (Review UI shows verbatim passage + provenance). Recorder: operator marker + timestamp + source version.
- **Reject** — reason required (stored, displayed in audit/trace); the claim leaves the working set and is final for that claim.
- **Edit** — writes a NEW amended value on the claim with `edited_by_operator=true`; the original extracted value, evidence links, and prior decisions remain; claim returns to `needs_review` and requires one explicit Approve to become `verified` — LLM output is never mistaken for an operator edit. Edit is always available and also amends `evidence_scope` and **adds** evidence links (`evidence_ids`) — the passage the operator found by hand when none was extracted. Links are only added, never removed.
- **Manual entry** (degraded-mode path, origin=`manual`) — form picks `field_key`, value, scope tag; optional link to an uploaded `document_version` evidence unit via locator picker. Enters as `needs_review`.
- **Conflict resolution** — with competing claims for one `field_key`, the operator approves one and rejects the others (reason required); resolution recorded on `claim_conflicts`. `supplier_lot` claims are never conflict-comparable: a per-lot table describes different batches of one field, so its rows stay separate claims and the applicability question belongs to the change-impact report. A disagreement between **different documents** may additionally open a cross-document change event (D-048); resolving the conflict by hand does not retroactively create one, and opening one does not resolve a conflict by itself; and a `basis="none"` cross-document event is closed by its own acknowledgement route, never by requiring a conflict row (D-048 addendum).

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

**How "we go with the newer document" is recorded (D-048 addendum).** Adopting a document's own value means deciding **its** claim: `POST /api/claims/{new_claim_id}/approve` (its evidence is already attached) or `POST /api/claim-conflicts/{id}/resolve`, which approves one claim and rejects the rest with a reason in one audited act. The superseded claim is then `reject`ed with a reason; it is never deleted or rewritten. `override` is **not** the adoption path: it replaces the value on the claim being edited and leaves `source_document_version_id` untouched, so overriding the older claim with the newer document's number would publish that number under the **old** document's provenance. `override` stays for values the operator types against a claim whose source is already correct (corrected invoice price, D-026). The event reaches `resolved` only when **every** id in `affected_claim_ids` is decided again (`verified | rejected`); approving the newer claim alone leaves it `report_ready`. A `basis="none"` event has no affected claim to decide: its reachable end state is `POST /api/change-events/{id}/resolve` with a required reason, which records `resolution.outcome="contradiction_acknowledged"`.

**Two documents that disagree, neither of them revised (D-048).** The same machinery covers a second shape: Document A and Document B are different documents, both already ingested, and they state different values for one product + field. Deterministic code orders them (`doc_creation_date` → `doc_received_date` → `uploaded_at` → document-type reliability; no comparable pair ⇒ **no ordering**) and records `kind=cross_document` with `recency` on the event. The older **verified** claim is what the flip targets; the newer document's claim stays `needs_review` and is never verified by the change path. When no ordering exists the pair is an unresolved contradiction: the report says so and recommends review, and no value is preferred. `supplier_lot` rows are still not competitors for one another — a lot cert and a typical-value datasheet disagree about *applicability*, not about which batch is real — so the flip targets the claim standing in the product-level slot, and the lot rows remain separate claims. When `recency.basis="none"` there is no flip target at all: `apply` flips nothing (it returns `[]`), no value is preferred, and the event is closed by the operator's acknowledgement — `POST /api/change-events/{id}/resolve` with a required reason — which sets `resolved` and `resolution={outcome:"contradiction_acknowledged", basis:"none", …}`. That route needs **no** `claim_conflicts` row: a conflict may never have been created (multi-valued fields, a hand-opened event, a pair the classifier skipped), so closure must not depend on one. Conflict resolution stays a separate review action; it neither opens nor closes a change event.

## 5-action human approval (D-026)

Every flagged discrepancy offers five actions, each writing an append-only `approval_records` audit row (activity, actor, human_name, decision, previous/proposed/final value, reason, evidence_ids, calculation_ids, claim_id):

- **accept** — approve the proposed claim (existing approve path) and accept a provisional calculation.
- **override** — replace with a manually entered value and verify in one act (previous/proposed/final recorded). **Only offered when a document conflict exists** — an open `claim_conflicts` group containing the claim, or an unresolved `cross_document` change event for the same product and field — otherwise `409`; an ordinary correction is an **Edit**. It is **not** how another document's value is adopted (D-048 addendum): it edits the value in place and keeps the claim's `source_document_version_id`, so the new number would carry the old document's provenance. Adopting a source's value is `accept` on that source's claim.
- **reject** — reject with a required reason; retained in history.
- **request_evidence** — claim stays `needs_review` with a `needs_evidence` flag; never verified.
- **defer** — claim stays `needs_review`; decision deferred with an audit row.

`request_evidence` and `defer` never move a claim to `verified`. The actor guard rejects agent/llm/model/ai/bot actors (403) on both claim and calculation approval. A field's published value is its **most recently verified** claim, so deciding one side of a two-claim disagreement without rejecting the other leaves the projection resting on row order rather than on an explicit decision — the reject of the superseded claim is part of the act, not cleanup (D-048 addendum).

## Disclosure classes (D-026, public projection)

Each public field carries a `disclosure_classes` value ∈ `verified | supplier-declared | estimated | unknown`: `verified` = a product-level verified claim; `supplier-declared` = a verified `supplier_typical`/`supplier_lot` claim; `estimated` = a calculated value (e.g. `carbon_footprint_per_part`); `unknown` = not verified. Internal calculation results (`material_purchase_cost`, `sourcing_by_country_pct`) are never public.

## Calculation approval (D-026)

A calculation whose inputs are all verified and whose validation passes is auto-approved (`approved_by=system:deterministic`); otherwise it is `provisional`/`conflict` and needs a human `accept` via `POST /api/calculations/{id}/approve`. The passport reads only `approved` calculations, so the latest calculation is never confused with the latest approved one.

Every human decision that can un-verify an input recalculates: approve, reject, **edit of a verified claim**, and **withdrawing an evidence support**. When a calculation can no longer be derived (an input is no longer `verified`), its `approved` row is stamped `superseded` and nothing is approved in its place — a derived number never outlives the evidence it rests on.

## Public projection (allow-list)

`GET /api/passport/{public_id}` returns only fields with status `verified` at publish time, their source *summaries* (document names/types/page refs), block/overall completeness, publication timestamp, and explicit status disclosures. Never returned: full evidence passages, internal documents, agent reports, internal-note markers, PII (tested — AT-015).

Source summaries are shape `sources[field_key] = [{title, doc_type, refs: ["p.1" | "sheet <name>" | "row <n>" | "chunk <n>"], host?}]`, deduplicated per claim link. They are built at publish time from the claim's evidence links and skip any document that is parked, judged `internal`/`noise`/`privacy_blocked`, or whose title carries an internal-note marker — the X-Ray names *where* a value came from, it never quotes what the passage said.
