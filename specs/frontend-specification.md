# Spec — Frontend (Next.js + TypeScript + Tailwind)

Port `:3000`. Provenance-first: no claim, conflict, or gap renders without its source summary; no public surface ever renders internal data. Keyboard-degradable (Tab/Enter throughout, no drag-only interactions). Clean, minimal Tailwind — polish is the first cut-order casualty, never correctness.

All four operator routes share one nav bar (Knowledge Workspace / Evidence Intelligence / Change Impact Center / External Research); the buyer-passport link appears on a route only when the published `public_id` is known. Citation and evidence chips deep-link: `/evidence?evidence=<id>` selects the claim that cites that unit and marks the passage (or says no claim cites it yet), and `/evidence?claim=<id>` selects a named claim.

## Routes & experiences (brief §10's four)

### `/` — Knowledge Workspace (operator)
- Product overview card (AMB-230/LH-SB-0230, manufacturer address, 10. upload target product selector).
- Document library: table of documents with classifier tags (`doc_type`, `language`, `relevance`), sha256 short, upload date; noise/privacy_blocked rows visible with parked reason (never silent). Per-document version numbers remain in stored provenance and version detail/change views, but are omitted from this summary table.
- **Processing activity strip:** live polling (`GET /api/documents` **and** `GET /api/dashboard`, so completeness and the publish-gate chip move with the strip, plus one final read when the queue drains) per-version `ingest_status` badges: `queued → parsing → extracting → linking → complete|failed|unparseable|parked` (error surface inline); `provider_status` (active `llm`/`judge` profiles) surfaced at the edge of this strip from `GET /api/dashboard` — it reports the profiles that are answering, not the ones requested.
- **Ask box (optional grounded answer, R16):** free-text question → `POST /api/ask` → answer text + evidence citation chips linking to the cited evidence units (each opens `/evidence?evidence=<id>`, which selects the citing claim and marks the passage). With `LLM_PROFILE=off` the box renders the retrieval-only **search parity** view (evidence results, no answer). Cut-first under deadline pressure.
- Upload panel (drag + file input + keyboard path); relevant version-confirmation modal when a potential new version of an existing document is detected ("already ingested" and "needs confirmation" flows inline).
- Document detail drawer: version list, page/sheet counts, LLM/raw parse preview toggle, link to claims derived from that version.

### `/evidence` — Evidence Intelligence (operator)
- Claims table grouped under the passport block each field feeds — `Identity`, `Materials`, `Origin & manufacturing`, `Sustainability`, with internal calculation inputs in a separate `Internal — never public` group (V1.1a follow-up) — and every row carries its own block label, so a claim read out of the list on its own still says which part of the passport it feeds; each row listing field_key, value, scope tag (colored: product_level / supplier_lot / supplier_typical / unknown), status, source summary; the claim detail names its block too; filters by field, block, value, status, scope, origin. Status prints in plain words — `Machine-extracted`, `Needs review`, `Human-approved`, `Rejected` — never `verified`/`extracted`, so a claim status cannot be read as a passport label (D-039); a four-card key above the claims explains each one.

- Claim detail: verbatim evidence passages (French shown alongside English when `text_en` exists), locator chips (page/sheet/row/cell + unit_hash), support/contradict/insufficient badges with `assessed_by`. The reviewer decides the claim here — **Approve** → `verified`; **Reject** with a required reason → `rejected`, final for that claim, and it leaves the claims list — and judges each passage — the row reads **Supports the claim / Contradicts the claim / Doesn't support the claim** (reason required for the last two), because the verdict is whether the passage cited for this claim supports it, never whether the value is true (D-105); the passage badge reads `supports claim | contradicts claim | doesn't support claim` beside its `assessed_by`. A withdrawn support returns a verified claim to `needs_review` and recalculates dependent calculations; judging a passage never verifies the claim by itself.
- **Edit this claim (D-053):** always available — corrects the value or applicability scope and adds evidence links chosen by hand from the product's corpus (`GET /api/evidence`), recorded in history and the audit trail; the claim returns to `needs_review`. The picker lists candidates **best match first** and each row shows the line that matched (the server's sentence-level `snippet`, never the whole unit) with its locator chips and document title, so a citation is chosen from the sentence rather than paged out of a page (D-106). An **Override** (replace and verify in one act) is enabled only for a claim in an open document conflict.
- Conflicts panel (competing claims for one `field_key`, e.g. mass 1.24 vs 1.42): each conflict is labelled with the same passport block, so the competitor is identified the same way as the claim it competes with; approve-one/reject-others flow with required reason; both sides linked to history. An e2e test (`e2e/evidence.spec.ts`) checks the block chip on every claim row and every conflict card against the server's `field_blocks`.
- **Reconciliation panel (D-026):** new-claim-vs-existing classifications (`new | correction | typo | duplicate | superseding | contradiction | insufficient`) from `GET /api/reconciliation-assessments`, each with the AI explanation, previous vs proposed value, and links to the source documents; the reviewer acts via the 5-action approval (accept / override / reject / request evidence / defer), each producing an audit record.
- **Calculation panel (D-026, operator-only):** deterministic results from `GET /api/calculations` — `carbon_footprint_per_part` (passport-visible), `material_purchase_cost` and `sourcing_by_country_pct` (internal-only, clearly marked "internal — never public"), each with formula/version, input claim references, output, currency and status (`approved | provisional | conflict | superseded`); a `Recalculate` action and a human `accept` for provisional/conflict rows. Internal cost/sourcing is never rendered on the public passport.
- Gaps panel: `[TBD]` slots, missing lot evidence, weak-evidence tags (informal HS notes).
- **Research-sourced claims (D-031):** claims whose `extraction_meta.source_class` is `external_research` are listed with their value, status, scope, the **source host** (linking to the page) and the **cited passage** as a verbatim snippet from `evidence_previews` — so the reviewer sees what was cited, not just that something was.
- **Publish readiness (D-030/D-031):** the completeness view renders `publish_gate` from `GET /api/products/{id}` — one card per block (Identity, Materials, Origin, Sustainability) showing verified/total, external-only, internal and **uncited** counts (a verified claim with no evidence link is a bare assertion, never counted as internal support), and a chip `would publish | would block publish` with the gate's own reason sentence. It is the same `review.publish_gate_report` the publish action enforces, so the operator sees exactly which blocks will stop the publish before pressing it.
- Manual-claim entry form (degraded-mode path; visible always): field picker, value, scope tag, and an optional evidence-unit link chosen from this product's evidence — ingested documents **and** web-research sources, searched by passage text (`GET /api/evidence`) — or typed by id. The picker marks external-research units, because a block cannot publish on external research alone; leaving the link empty makes the claim an uncited operator assertion.

### `/research` — External Research (operator, D-027/D-028)
- Run form: query, topic (`origin | tariff | environmental | dpp | other`), backend selector (from `GET /api/research` `backends`; `auto` labelled as WebRouter order), max results 1–20. Posts `POST /api/research` with the demo `product_id`.
- Result banner: `ok | no_results | provider_off | provider_error`, the backend that answered (with the requested pin when different), run id, retrieval timestamp, and a per-status note. `provider_error` reads "nothing was invented in its place".
- Source cards: linked title, host, retrieval timestamp, `content_source`/format, evidence-unit count, document/version ids, truncated content SHA-256 (full value on hover), evidence ids, `reused` badge for identical content. The title is display-only and falls back to the host when the extracted title is unreadable (some backends return a PDF's title in a broken charset); the stored title is never rewritten.
- **Claim from a source (D-029/D-030):** every source card carries an inline form selecting the **passage the operator read** — a picker over `evidence_units` (id, chunk number, opening snippet) supplied by `POST /api/research`, defaulting to no selection so the claim can never silently cite the first chunk — then the field (DPP field set), the value read, and a scope defaulting to `unknown`; it posts to `POST /api/research/sources/{evidence_id}/claims` with the chosen unit's id. The card reports the created `needs_review` claim id and the evidence unit it cites, links to `/evidence`, and states that approval stays human and that a block cannot be published on external research alone.
- Failures and skipped pages listed, never hidden; recent-runs table (query, topic, status, provider, counts, timestamp).
- The page states the boundary inline: research never creates or approves a claim — the operator reads the source and enters a claim by hand against the evidence unit. Internal operator route only; never linked from the public passport.

### `/change` — Change Impact Center (operator)
- Change event list (refreshed every ~2s while any event is open, with a manual Refresh): **kind** shown as `Revision` or `Different document` (D-048), the compared documents/versions, status `pending_confirmation|investigating|report_ready|resolved`, timestamps. A cross-document row names **both** documents and the deterministic ordering in one sentence (`CU-26-0611.pdf, 2026-05-24 · newer by document date · vs AMB_Series_Product_Overview.pdf, 2026-03-01`), or says `same date and reliability — unresolved, not newer` when `recency.basis="none"`; the ordering is read from the server, never inferred in the page. Version-confirmation action only for `revision` events in `pending_confirmation`; the cross-document kind has nothing to pair, so it offers *Run investigation* directly.
- Investigation trace view: iteration-by-iteration tool calls (name → input → result summary) rendered from `agent_runs.trace` — the agent's thinking made visible (differentiator beat).
- Impact report card: changed values, affected claims (severity), applicability findings, uncertainties, unresolved questions, recommended actions — each row linking to its cited evidence IDs (each opens `/evidence?evidence=<id>`, the citing claim with that passage marked).
- Post-report state: claims flipped to `needs_review` (badge "auto-flagged by change agent") with a re-approve path back into review. The report card offers the pair explicitly — **Approve <newer doc> claim** and **Reject superseded claim (reason required)** — or one conflict-resolution action when the pair already has a `claim_conflict`; the event is shown `resolved` only after every affected claim is decided. There is no `Override` control for adopting the newer value (override belongs to a claim whose source is already correct), and for `recency.basis="none"` the card offers **Acknowledge contradiction** (reason required, calling `POST /api/change-events/{id}/resolve`) instead of approve/reject, with the sentence `no ordering — not a supersession`; the event reads `resolved` with that reason shown once acknowledged.

### `/passport?public_id=<id>` — Buyer Passport (**public**; no auth; served for phones; media-print friendly)

The route is a static shell keyed by the public id, because the V1 frontend is a static export (D-070). The printed URL, the QR code and the backend's `qr_target` stay `/passport/<public_id>`; a CloudFront Function rewrites that to this shell for the *origin* request (`specs/v1/lambda-s3-setup.md` §7). That rewrite is invisible to the browser: a scanned code hydrates with `/passport/<id>` in the address bar and **no query string**, so the shell resolves the id from the query *or* the path (`?public_id=` first, then the last path segment) — internal links use the query form, and both forms are one page. With no id resolvable the page reports that the link is not published rather than waiting (D-103).
- Verified fields grouped by block with values + units + **one disclosure label per field, in one vocabulary** (D-039): `Verified`, `Supplier-declared · typical`, `Supplier-declared · lot`, `Estimated`, and `Under review` for a field the corpus knows but the snapshot does not publish. The summary at the top of the page (`Disclosures`) and the printed key (`How to read the labels`) use exactly the same words; the payload's `status_disclosures` strings (`supplier-typical value`, `supplier-lot value`, `estimated (calculated)`) are translated into them and never printed raw, and `ISO 9001 — in progress` keeps its own status note because a certification state is not a class of evidence.
- Completeness % + block bars + "last published" timestamp + version number; "supply gap" callouts for fields known-but-unverified.
- **Source line under every published value (always visible):** the payload's `sources` per field — document name, type and page/sheet/row refs, deduplicated — rendered directly under the value it supports, so a disclosure chip never travels without its provenance. Never evidence verbatim text, never internal file names beyond allow-listed source titles, never agent reports. The page must not fetch an internal endpoint to enrich this view: what the projection omits stays omitted.
- **Under-review toggle:** expands the projection's `blocks[*].under_review` — fields the corpus knows but this snapshot does not publish — **grouped under the same four cards as the values** (Identity, Materials, Origin & manufacturing, Sustainability), so an open sustainability field reads with sustainability rather than in one alphabetical run (D-041). The flat `gap_disclosures` strings remain the fallback for snapshots published before the grouping. The toggle is not the gate on provenance.
- QR visible in the operator UI (downloadable PNG) — the buyer page is the QR target.
- The buyer page also renders that same QR (its `public_id` endpoint) with a download action, because a buyer prints or saves the page and hands it on; the code still encodes the stable `public_id`, so the printed page never pins an old version.

## UI flow (story)

One operator story and one buyer story, drawn from the four routes above. Every arrow below is a real user action or a server-owned transition; no arrow is agent-driven except where marked (and then it only produces a report).

### Story maps

```mermaid
flowchart TD
    subgraph WS["Knowledge Workspace — / (operator)"]
        W1["Open workspace<br/>AMB-230 · manufacturer · completeness"] --> W2["Upload documents<br/>drag · file input · keyboard path"]
        W2 --> W3{"Same title,<br/>different bytes?"}
        W3 -- "no" --> W4["Version 1 created<br/>sha256 recorded"]
        W3 -- "yes" --> W5["Confirm: new version<br/>of the same document?"]
        W5 -- "cancel" --> W2
        W5 -- "confirm" --> W6["version_no + 1<br/>change event: pending_confirmation"]
        W4 --> W7["Processing strip polls ~2s<br/>queued to parsing to extracting to linking"]
        W6 --> W7
        W7 --> W8{"Terminal status?"}
        W8 -- "complete" --> W9["Claims + evidence units stored<br/>nothing is auto-verified"]
        W8 -- "failed / unparseable" --> W10["Inline error badge<br/>document listed, not indexed"]
        W8 -- "privacy_blocked / parked" --> W11["'excluded (privacy)' row<br/>no content ever rendered"]
        W9 --> W12["Ask box (optional)<br/>grounded answer + citation chips"]
    end

    subgraph EV["Evidence Intelligence — /evidence (operator)"]
        E1["Claims table<br/>field · value · scope tag · status"] --> E2["Claim detail<br/>verbatim passages + locator chips"]
        E2 --> E3{"What does the field look like?"}
        E3 -- "one candidate" --> E4["Support / contradict / insufficient<br/>assessment shown with assessed_by"]
        E3 -- "competing values" --> E5["Conflict panel<br/>approve one, reject others with reason"]
        E3 -- "empty / TBD / weak" --> E6["Gaps panel<br/>gap stays a gap, never a value"]
        E4 --> E7{"Satisfies the buyer's 12 points?"}
        E5 --> E7
        E6 --> E8["Manual claim entry<br/>degraded-mode path, always visible"]
        E8 --> E7
        E7 -- "reject" --> E9["Rejected with reason<br/>kept in history"]
        E7 -- "approve" --> E10["Verified claim<br/>operator marker in history"]
    end

    subgraph PUB["Publish (review gate)"]
        P1{"Every DPP block<br/>has a verified claim?"}
        P1 -- "no" --> P2["Publish disabled<br/>completeness widget shows the gap"]
        P2 --> E1
        P1 -- "yes" --> P3["Operator presses Publish"]
        P3 --> P4["Immutable passport version<br/>+ QR (operator can download PNG)"]
    end

    subgraph CH["Change Impact Center — /change (operator)"]
        C1["Change event list<br/>pending_confirmation · investigating · report_ready · resolved"] --> C2["Confirm the version pairing"]
        C2 --> C3["Agent investigates, read-only, max 6 iterations"]
        C3 --> C4["Investigation trace<br/>tool call to input to result, per iteration"]
        C4 --> C5["Impact report<br/>changed values · affected claims · uncertainties · recommendations"]
        C5 --> C6["Deterministic service flips affected claims to needs_review"]
        C6 --> C7["Operator re-decides in /evidence"]
        C7 --> P1
        C7 --> C8["Every affected claim settled<br/>change event resolved"]
    end

    subgraph BP["Buyer Passport — /passport/{public_id} (public)"]
        B1["Scan QR on phone"] --> B2["Verified fields only<br/>values · units · disclosure chips"]
        B2 --> B3["Completeness % + block bars<br/>last published · version number"]
        B3 --> B4["Source and Gap X-Ray toggle<br/>source titles + page refs only"]
    end

    W12 --> E1
    W10 --> E1
    W11 --> E1
    W6 --> C1
    E10 --> P1
    P4 --> B1
```

### The story in words

1. **Operator arrives** at `/` with product AMB-230 selected, sees the document library and how complete the passport currently is.
2. **Uploads a batch.** Each file becomes an immutable version; the processing strip narrates classification, extraction and evidence-linking. Noise parks itself with a visible reason; nothing disappears silently.
3. **Investigates** in `/evidence`: reads verbatim passages with page/sheet locators, sees scope (`product_level` / `supplier_lot` / `supplier_typical` / `unknown`), resolves the mass conflict (1.42 kg approved from the spec sheet, 1.24 kg rejected with a reason — both kept in history), recognizes that supplier-typical recycled content is not the product's recycled content, and leaves the `[TBD]` gaps as gaps.
4. **Publishes** only when every block has at least one verified claim. The gate is a deterministic server check, not a UI preference; publication is the operator's button, and the snapshot is immutable.
5. **A buyer scans the QR** and sees a projection: verified values, disclosures, completeness, and source titles with page refs behind the X-Ray toggle. Never evidence text, never internal file names, never agent output.
6. **A revised supplier document arrives.** The upload is recognized as a *possible* new version and asks the operator to confirm before anything is created. Confirmation creates the new version and a change event; the agent then reads (documents, versions, claims, evidence), writes one report, and stops.
7. **The report changes nothing by itself.** A deterministic service flips the affected verified claims to `needs_review`; the passport keeps serving the last published snapshot until the operator re-approves and re-publishes, at which point the same `public_id` serves the new version.
8. **Degraded mode is the same story.** With `LLM_PROFILE=off` the upload and processing beats show no auto-extracted claims, so the operator types claims in the manual-entry form (field, value, scope, optional evidence link), then approves, publishes and re-publishes exactly as above. Retrieval, review and publish never depend on a remote provider — Standard RAG is the only path, not a fallback.

### Publish and re-publish (passport versioning)

```mermaid
flowchart LR
    V["Verified claims<br/>in every block"] --> G{"Publish gate<br/>server-side, deterministic"}
    G -- "block missing" --> G1["400: block X has no verified claim<br/>UI keeps Publish disabled"]
    G -- "all blocks covered" --> P["Operator presses Publish"]
    P --> V1["passport_versions v1<br/>immutable"]
    V1 --> S["/passport/{public_id}<br/>allow-listed projection"]
    S --> Q["QR encodes the same public_id"]
    N["New document version<br/>confirmed by operator"] --> AG["Agent report<br/>recommends only"]
    AG --> F["Deterministic flip<br/>verified to needs_review"]
    F --> R["Public projection drops the field<br/>discloses it as under review"]
    R --> P2["Operator re-approves the corrected claim"]
    P2 --> P
    P --> V2["passport_versions v2<br/>immutable"]
    V2 --> S
    Q --> S
```

The stable `public_id` in the middle is the point of the story: printed QR codes never break, and a buyer is never stranded on a stale passport.

## Behavior & guards

- Polling cadence ~2s on processing strips; stop on terminal status; error toasts with `ingest_error`.
- Degraded-mode parity: every operator action reachable with `LLM_PROFILE=off` (manual entry → approve → publish path exercised by E2E test too).
- Optimistic status updates only for terminal-safe ops (approve/reject/edit); versioning and publish flows always round-trip server-side (immutability is server-owned).
- All times UTC ISO-8601, rendered local.
- No UI call path exists into `99_Misc` or privacy-blocked files; they appear only as "excluded (privacy)" rows without content.

## Sign-in and product selection (V1.1b, D-078)

- **With a provider configured** (`NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`), the four operator routes render a sign-in gate instead of their content, and the navigation shows the signed-in email with a sign-out control. `/passport/{public_id}` is never gated.
- **Without one**, every operator route renders as it does in V0: no provider, no network, one demo tenant. This is what the E2E suite exercises.
- The browser holds the Supabase session only. Sign-in is a client-side call; the access token is attached as `Authorization: Bearer …` to every `/api` request from one place (`lib/api.ts`), and the tenant and role are resolved server-side from `memberships`. The UI never picks a tenant, and hiding a control is never the control.
- **Product:** the active product is a stored choice, seeded from the dashboard's product list (first product of the tenant when nothing valid is stored, cleared on sign-in). A tenant with more than one product gets a selector on the workspace; every other surface follows the selection. `NEXT_PUBLIC_PRODUCT_ID` is a fallback for the demo surface only, never the identity of the tenant's product.
- **Empty tenant:** a tenant whose product list is empty shows an explicit state ("This manufacturer has no product yet") in place of the product card, upload panel, processing strip and ask box — never an indefinite "Loading the product summary…". The state is about the data being absent, not the request being slow: a dashboard that is still loading keeps the loading copy.
- An auth-refused request surfaces the API's message; there is no silent fallback to demo data when a provider is configured.

## API mapping

Components consume only `/api/*` from `specs/api-specification.md`; no direct DB access from the frontend. Public route `/passport?public_id=<id>` (and `/passport/<id>` through the CloudFront rewrite) consumes exactly `GET /api/passport/{public_id}` (+qr.png image URL) — a single projection call, enforced server-side.
