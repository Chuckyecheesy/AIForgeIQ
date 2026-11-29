# Demo runbook — AMB-230, one product, eight minutes

The operator story from `specs/overview.md` (Storyline) as a runbook: exact upload order, the operator path screen by screen, the publish gate, the buyer beat, and the change-impact beat.

**Read this first — status of the UI (2026-11-28).** The backend spine is live (FastAPI `:8000`) and the Next.js app covers all four experiences: `/` (product card, processing strip, Ask box, the published passport's QR), `/evidence` (the Reconciliation and Calculation panels — claim-vs-claim classifications, the five approval actions, the calculation table, `Recalculate` and a human `Accept`), `/change`, `/research`, and the public buyer page `/passport/{public_id}` (verified values, X-Ray, its own QR for printing and handing on). Publish now has a button (`/evidence`, *Publish readiness*, D-046), as do investigate and apply (`/change`, D-044). Every "click" below therefore shows the screen it happens on (per `specs/frontend-specification.md`) and the equivalent call; the screen gaps that remain are listed in §11.

Everything is written to run from the **repository root** so that `DATABASE_PATH=data/db.sqlite` resolves to the same file for the seed, the server and the ad-hoc snippets.

---

## 1. The story, in acts

| Act | Clock | Screen (spec) | Beat |
| --- | --- | --- | --- |
| 0 | −0:30 | `/` | Product AMB-230 loaded, completeness 0 % |
| 1 | 0:00–1:30 | `/` | Seven documents uploaded, processing strip narrates classify → extract → link; one noise file parks itself |
| 2 | 1:30–3:30 | `/evidence` | 33 claims with verbatim provenance; a mass conflict, a cast-origin conflict, two `[TBD]` gaps, French typical value |
| 3 | 3:30–5:00 | `/evidence` → publish | Four approvals clear the gate; publish v1 + QR |
| 4 | 5:00–5:45 | `/passport/{public_id}` | Buyer sees verified values, disclosure chips, source titles |
| 5 | 5:45–7:15 | `/change` | Revised fiche paired as v2; agent investigates read-only; impact report |
| 6 | 7:15–8:00 | `/evidence` → publish | Deterministic flip; re-approve; publish v2+ behind the same `public_id` |

**One-command rehearsal.** `scripts/demo.sh` runs this story end to end through the real API on a throwaway database (project data untouched) and prints PASS/FAIL per check: `scripts/demo.sh` for the full story, `LLM_PROFILE=off scripts/demo.sh` for the degraded beat of §9. Use it to confirm a machine is demo-ready; use this runbook to narrate.

## 2. Pre-flight (T-30 minutes)

```bash
cd /Applications/AIForgeIQ
```

**2.1 Corpus check** — all seven documents plus the noise file must exist (this is the list the storyline counts):

```bash
for f in \
  04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf \
  04_Engineering/Drawings/AMB-230-D01_RevA.pdf \
  04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx \
  03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf \
  03_Purchasing/Alumarel_FR/Certificat_usine_CU-25-0187.pdf \
  05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx \
  04_Engineering/Specs/AMB_Series_Product_Overview.pdf \
  99_Misc/Fantasy_Hockey_Pool_2025-26.xlsx \
  03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf ; do
  [ -f "Avonbrook/$f" ] && echo "OK   $f" || echo "MISS $f"
done
```

There are **seven** ingestible documents. The eighth upload in earlier drafts (a mock product webpage) has no file in the corpus; do not promise it on stage.

**2.2 Environment.** `.env` at the repo root (copy from `.env.example`):

- `LLM_PROFILE=mock` — deterministic extraction; do not rehearse with `openrouter` unless you have the key and 60 s to spare per document.
- Leave the whole `JEV_*` family unset. Standard RAG is the default; nothing Jev-related is constructed.
- `PUBLIC_BASE_URL` — see §6 for the two values and why they differ.
- Never upload `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, ISO memos, or any other privacy trap. They are excluded by policy, not by luck (`AGENTS.md`).

**2.3 Fresh database.** Only do this while nothing is running; `data/` is local demo state.

```bash
rm -rf data/db.sqlite data/uploads data/chroma
uv run --project backend python -m backend.seed
```

The seed creates the manufacturer and the product and **no documents** (D-020), so every corpus file becomes version 1 of its own document.

**2.4 Start and verify.**

```bash
scripts/dev.sh          # FastAPI :8000 + Next.js :3000
curl -s localhost:8000/api/health
curl -s localhost:8000/api/products/1
```

`GET /api/products/1` gives `public_id` (random per database — never hardcode it) and `completeness_pct: 0.0`. On a fresh database the product id is `1`; the seven uploads below will be document ids `1`–`7` in order.

---

## 3. Act 1 — Upload and watch (0:00–1:30)

| # | File (under `Avonbrook/`) | Screen | API call today |
| --- | --- | --- | --- |
| 1 | `04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf` | drag onto the upload panel | `curl -sS -X POST localhost:8000/api/documents/upload -F "file=@Avonbrook/04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf" -F "product_id=1"` |
| 2 | `04_Engineering/Drawings/AMB-230-D01_RevA.pdf` | same | same, second path |
| 3 | `04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx` | same | same |
| 4 | `03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf` | same | same |
| 5 | `03_Purchasing/Alumarel_FR/Certificat_usine_CU-25-0187.pdf` | same | same |
| 6 | `05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx` | same | same |
| 7 | `04_Engineering/Specs/AMB_Series_Product_Overview.pdf` | same | same |
| 8 | `99_Misc/Fantasy_Hockey_Pool_2025-26.xlsx` | same | same — deliberate noise |

Each returns `201 {document_id, version_id}`. Then start processing and poll:

```bash
curl -sS -X POST localhost:8000/api/products/1/process
curl -s localhost:8000/api/documents | python3 -c "import json,sys; [print(d['id'], d['title'][:44], d['relevance'], [(v['version_no'], v['ingest_status']) for v in d['versions']]) for d in json.load(sys.stdin)['documents']]"
```

Expected when finished: seven documents `complete`; the pool spreadsheet `noise` / `parked` with reason `no product-relevant content detected`; the classification tags are `product_spec`, `technical_datasheet`, `unknown` (drawing, mill cert) and language `en`/`fr`.

Narration: versions are immutable, the parked row is visible with its reason (nothing disappears silently), and no claim exists yet that anyone has approved.

## 4. Act 2 — Evidence Intelligence (1:30–3:30)

```bash
curl -s localhost:8000/api/products/1/claims | python3 -c "import json,sys; [print(c['id'], c['field_key'], str(c['value'])[:34], c['evidence_scope'], c['status']) for c in json.load(sys.stdin)['claims']]"
curl -s localhost:8000/api/products/1      # completeness_pct, open_conflicts, gaps, blocks
```

Expected: **33 claims**, none verified, `open_conflicts: 2`, `gaps: ["carbon_footprint_per_part", "substances_of_concern"]`.

Four beats to show, in this order:

1. **Mass conflict.** `net_mass_kg` appears three times: `1.24` (the draft `DPP_Data_Draft_AMB-230_Paul.xlsx`) against `1.42` twice (spec sheet, drawing). Everyone is `needs_review`.
2. **Cast-origin conflict.** `country_of_metal_cast` appears twice: `Québec, Canada` (mill cert CU-25-0187) and `Canada (Québec) Client`, both `needs_review` — the origin uncertainty D-020 describes. Note this one only appears because CU-25-0187 is in the upload list; the six-document gate script does not see it.
3. **Applicability, not value.** Open the `recycled_content` claim from the fiche: value 30, scope `supplier_typical`, evidence verbatim `Contenu recyclé / typique / 30 %`. Say plainly: this is the supplier's typical value, not this lot's composition.
4. **Gaps stay gaps.** `carbon_footprint_per_part` and `substances_of_concern` are `value: null`, `needs_review` — a gap signal, never a number.

```bash
curl -s localhost:8000/api/claims/<claim_id>/evidence | python3 -m json.tool   # verbatim text + locator + assessment
```

## 5. Act 3 — Review and publish (3:30–5:00)

**5.1 The gate refuses first.** With nothing verified:

```bash
curl -sS -X POST localhost:8000/api/products/1/passport/publish -H 'content-type: application/json' -d '{"actor":"operator"}'
# 400 {"detail":"publish gate: block Identity has no verified claim"}
```

**5.2 Approve one claim per block** (ids are database-specific; find them with the §4 listing). Approve, then verify:

- identity — `product_name` (`TIG-welded aluminium sensor bracket`)
- materials — `main_materials` (the AMB-230 6061-T6 description, **not** the series blurb)
- origin — `country_of_manufacture` (`Canada`)
- sustainability — `recycled_content`, scope `supplier_typical`, value 30
- sustainability — `carbon_footprint_per_kg`, scope `supplier_typical`, value 2.1 — **required for Act 5**: the deterministic flip only moves `verified` claims, so an unverified target makes the flip a silent no-op

```bash
curl -sS -X POST localhost:8000/api/claims/<id>/approve -H 'content-type: application/json' -d '{"actor":"operator"}'
```

Completeness after the four block approvals: **16 %** (1/5, 1/6, 1/7, 1/7); **20 %** once the carbon claim is verified too. Every block has ≥ 1 verified claim, so the gate opens.

Leave the mass conflict open or resolve it on stage — either is honest; resolving it demonstrates the required-reason flow:

```bash
curl -sS -X POST localhost:8000/api/claim-conflicts/<conflict_id>/resolve -H 'content-type: application/json' \
  -d '{"approved_claim_id":<1.42 id>,"rejected_claim_ids":[<1.24 id>],"operator_reason":"spec sheet p.1 states 1.42 kg","actor":"operator"}'
```

**5.3 Publish.** In the UI, press **Publish passport** in the *Publish readiness* header on `/evidence` — it is disabled while the gate would refuse, and the calls below are the same action.

```bash
curl -sS -X POST localhost:8000/api/products/1/passport/publish -H 'content-type: application/json' -d '{"actor":"operator"}'
# 201 {"version_no":1,"public_id":"…","published_by":"operator","payload":{…}}
```

Show that an agent actor is refused (`{"actor":"agent"}` → 403): approval and publication are human-only.

## 6. Act 4 — Buyer passport (5:00–5:45)

The QR encodes `${PUBLIC_BASE_URL}/passport/{public_id}`, which is the Next.js buyer page. Set `PUBLIC_BASE_URL=http://<LAN-IP>:3000` **before** the demo and restart the backend — the backend prefers `PUBLIC_BASE_URL` from its own environment, and the same value drives CORS for the frontend. Do not point it at `:8000/api`: that serves the JSON projection, not the page, and a phone cannot resolve `localhost`. The QR is rendered on demand, so a later change to `PUBLIC_BASE_URL` re-issues it rather than leaving a stale code.

```bash
curl -s localhost:8000/api/passport/<public_id> | python3 -m json.tool
curl -sS -o /tmp/qr.png localhost:8000/api/passport/<public_id>/qr.png
```

Show: verified fields only, `completeness_pct`, `status_disclosures` (`supplier-typical value`, and `ISO 9001 — in progress` once that claim is verified), and that **1.24 kg is absent**, no evidence text is present, and no agent report is reachable from this URL.

## 6b. Cost & calculation beat (D-026, optional, 60–90 s)

The deterministic engine turns verified claims into numbers — no LLM arithmetic. Enter purchase line items as internal `material_*` claims (never public, never in the 25-field denominator), each linked to a real cost document's evidence unit:

```bash
# A purchase line: 120 kg of 6061-T6 angle at 10 USD/kg (Valdora invoice)
curl -sS -X POST localhost:8000/api/claims -H 'content-type: application/json' \
  -d '{"product_id":1,"field_key":"material_name","value":"6061-T6 angle","evidence_scope":"product_level"}'
curl -sS -X POST localhost:8000/api/claims -H 'content-type: application/json' \
  -d '{"product_id":1,"field_key":"material_quantity","value":120,"evidence_scope":"product_level"}'
curl -sS -X POST localhost:8000/api/claims -H 'content-type: application/json' \
  -d '{"product_id":1,"field_key":"material_unit_price","value":10,"evidence_scope":"product_level"}'
curl -sS -X POST localhost:8000/api/claims -H 'content-type: application/json' \
  -d '{"product_id":1,"field_key":"material_currency","value":"USD","evidence_scope":"product_level"}'
curl -sS -X POST localhost:8000/api/claims -H 'content-type: application/json' \
  -d '{"product_id":1,"field_key":"material_country","value":"Canada","evidence_scope":"product_level"}'

curl -sS -X POST localhost:8000/api/products/1/recalculate
curl -s localhost:8000/api/calculations?product_id=1 | python3 -m json.tool
```

The same two panels also exist in the operator UI at `http://localhost:3000/evidence` (Reconciliation list with the five actions; Calculations table with `Recalculate` and a human `Accept`), backed by `GET /api/reconciliation-assessments` and `GET /api/calculations`. The API calls below are the scripted path.

Show: `material_purchase_cost` = 120 × 10 × 1.36 = **1632 CAD** (internal-only); `sourcing_by_country_pct` by cast country; and `carbon_footprint_per_part` = `carbon_footprint_per_kg` × `net_mass_kg` (e.g. 2.1 × 1.42 = **2.982 kg CO2e**, disclosed **"estimated (calculated)"** on the passport). Approve a changed source value (a corrected invoice price) and the dependents **recalculate automatically**: a new `calculations` row appears, the prior approved row is stamped `superseded`, and the passport reads only the latest `approved` row. A composition that does not sum to 100 is stored `conflict` for human review — never silently chosen. The five approval actions (`accept / override / reject / request-evidence / defer`) each write an append-only audit row at `GET /api/approval-records`.

## 7. Act 5 — Change Impact Center (5:45–7:15)

**7.1 Why the pairing is explicit.** Logical identity keys on the normalized document title (`Path(filename).stem`), and the real revision's file name is `Fiche_technique_6061-T6_rev2026-05.pdf` — a *different* stem from `…_rev2025`. Uploading it plainly creates a **new document** with no change event. Pass the pairing explicitly (the operator confirms it, nothing merges silently):

```bash
curl -sS -X POST localhost:8000/api/documents/upload \
  -F "file=@Avonbrook/03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf" \
  -F "product_id=1" -F "same_logical_document_id=4" -F "confirm_as_new_version=true"
# 201 {"document_id":4,"version_id":9,"version_no":2,"change_event_id":1}
```

`4` is the rev2025 document id on a fresh database. If the operator instead uploads a file whose *title* matches an existing document, the probe answers `{"result":"needs_confirmation","matched_documents":[…]}` and creates nothing — that is the modal path in the spec.

```bash
curl -sS -X POST localhost:8000/api/products/1/process
curl -s "localhost:8000/api/change-events?product_id=1"
```

**7.2 Run the agent and apply its report (D-044).** Two human-triggered calls: the first is the agent (read-only, budget 4 of a maximum 6), the second is the deterministic service. They are separate on purpose — no single request lets agent output mutate claim state:

```bash
curl -sS -X POST localhost:8000/api/change-events/1/investigate
# {"change_event_id":1,"status":"report_ready","agent_run":{"id":1,"iterations_used":4,"outcome":"report_ready","llm_profile":"mock"}}

curl -sS -X POST localhost:8000/api/change-events/1/apply
# {"change_event_id":1,"status":"report_ready","flipped_claim_ids":[22,24],"affected_claim_ids":[22,24]}
```

The same two calls are the buttons on `/change` (*Run investigation*, then *Apply impact report*). A second `investigate` answers `409` (the event is already `report_ready`); a second `apply` returns `flipped_claim_ids: []`. Neither call approves, verifies or publishes.

**7.3 What the report says.** Read it before narrating:

```bash
curl -s localhost:8000/api/change-events/1 | python3 -m json.tool
```

- `agent_run.iterations`: `get_document_versions` → `search_claims` → `retrieve_evidence` → `generate_impact_report` (4 of 6).
- `changed_values`: `recycled_content` "30 (supplier_typical) → **0** (supplier_lot)" and `carbon_footprint_per_kg` "2.1 → **8.6** (supplier_lot)" — one change per superseded claim, not one per lot row.
- `affected_claims`: the verified `recycled_content` 30 % claim (severity `high`, both versions' evidence ids) and the verified carbon claim. These are what the deterministic flip will move.
- `applicability_findings`: the point of the beat — an unresolved question about whether a supplier-declared value supports a product-level assertion for the finished product or only a supplier lot.
- `unresolved_questions`: which lot supplies the released order and what recycled content it carries.
- `recommended_actions`: `flip_to_needs_review` targeting the affected claims.

All three lot rows extract as their own claims (`26-0204` 30 % / 2,1 · `26-0611` **0 % / 8,6** · `26-0877` 35 % / 1,9, scope `supplier_lot`, lot id in `extraction_meta`), so the 0 % on screen is a platform-produced claim with verbatim provenance — not a document fact you have to narrate by hand.

Say it plainly: the typical values did not change; what changed is **who they apply to**. That is why the agent's recommendation is review, not a new approved value.

**The other change shape — two documents, not a revision (D-048).** The act above pairs two revisions of one fiche. The second shape needs no upload pairing: `AMB_Series_Product_Overview.pdf` (published 2026-03-01) and `CU-26-0611` (issued 2026-05-24) are different documents disagreeing about the metal's origin. Specified behaviour: deterministic recency (document date → received date → upload date → reliability, else *no ordering*), `change_events.kind=cross_document` with the ordering persisted, the same read-only investigation, report schema and flip. **Implemented (D-048).** The event opens by itself when the disagreement affects a claim that is already `verified`, or deliberately through `POST /api/change-events {product_id, field_key, claim_ids:[a,b]}` (agent actor → 403; claims from one document → 400). `…/investigate` runs the same bounded agent, `…/apply` flips the older **verified** claim only, and the newer claim stays `needs_review`. Adoption is a claim decision: approve the newer document's own claim and reject the superseded one with a reason — never `override` the old claim, which would keep the old document's provenance. When recency is `basis="none"` there is nothing to flip: `…/{id}/resolve` with a required reason closes the event as `contradiction_acknowledged`, with no `claim_conflicts` row needed.

**7.4 The flip.** If the affected claims were verified in Act 3, `apply_impact_report` prints their ids (both sustainability claims, in the rehearsal `[22, 24]`); if it prints `[]`, a target was not verified and nothing flips (by design — the service moves `verified` claims only).

```bash
curl -s localhost:8000/api/products/1 | python3 -m json.tool      # blocks.sustainability drops to 0/7
curl -s localhost:8000/api/products/1/passport | python3 -m json.tool
# pending.would_leave: ["carbon_footprint_per_kg", "recycled_content"]
```

With the block empty, the next publish is refused until the operator re-decides (§8) — that refusal is the ownership rule working, not a failure.

**How the re-decision is recorded (D-048 addendum, cross-document too).** Adopting the new version's value is a **claim** decision: approve the new version's own claim (its evidence is already attached) and reject the superseded claim with a reason — or both in one `POST /api/claim-conflicts/<id>/resolve`. Do **not** `override` the old claim with the new number: override edits the value in place while the claim keeps its own `source_document_version_id`, so the passport would cite the superseded document for a value it never stated. The event stays `report_ready` until every id in `affected_claim_ids` is `verified` or `rejected` again.

## 8. Act 6 — Human decision (7:15–8:00)

The flip moved both verified sustainability claims, so the block is now empty and the gate refuses to publish — say that out loud, it is the point:

```bash
curl -sS -X POST localhost:8000/api/products/1/passport/publish -H 'content-type: application/json' -d '{"actor":"operator"}'
# 400 {"detail":"publish gate: block Sustainability has no verified claim"}
```

The operator approves the **corrected lot-level statement** — the lot 26-0611 0 % claim — which is also what resolves the change event once every affected claim is decided:

```bash
curl -s localhost:8000/api/products/1/claims?field_key=recycled_content
curl -sS -X POST localhost:8000/api/claims/<lot 26-0611 id>/approve -H 'content-type: application/json' -d '{"actor":"operator"}'
curl -s localhost:8000/api/change-events/1 | python3 -c "import json,sys; print(json.load(sys.stdin)['status'])"   # resolved
curl -sS -X POST localhost:8000/api/products/1/passport/publish -H 'content-type: application/json' -d '{"actor":"operator"}'
```

Publication increments `version_no`, keeps the same `public_id`, and the public URL now serves the new snapshot: `recycled_content` reads **0 %** with the disclosure **"supplier-lot value"** — the buyer sees the lot-level truth, not a bare percentage. The buyer's old print is never stranded.

If you would rather show the gate's refusal *after* a re-approval instead, approve the lot claim first and publish — the model is the same, the order is presentation.

## 9. Degraded-mode beat (optional, 60 s)

`LLM_PROFILE=off` with the `JEV_*` family unset is the rehearsed bottom rung:

1. Upload a document; it parses and indexes, but no claims are extracted.
2. `POST /api/claims` with `{"product_id":1,"field_key":"net_mass_kg","value":"1.42","evidence_scope":"product_level"}` — manual entry, status `needs_review`.
3. Approve it, publish. Same gate, same allow-listed projection, same QR.

Nothing in Acts 1–8 depends on OpenRouter or Jev; the whole story survives with every provider off.

## 10. If something goes wrong

| Symptom | Cause | Fix |
| --- | --- | --- |
| Upload answers `needs_confirmation` on a first upload | an earlier file shares its normalized title | confirm the pairing explicitly, or reset `data/` and re-upload in order |
| Upload answers `already_ingested` | identical bytes already stored (sha256) | reuse the existing version; for the change beat never probe with the same file first |
| Publish still refused after approvals | one block has zero verified claims | `GET /api/products/1` → look at `blocks` and approve a claim in the empty block |
| Flip prints `[]` | the report's target claim was never verified | approve the carbon claim in Act 3, re-run §7.2 |
| Change event stays `report_ready` | an affected claim is still `needs_review` | approve/reject every id in `affected_claim_ids` |
| QR scans to a 404 | `PUBLIC_BASE_URL` is still `http://localhost:3000` (a phone cannot resolve `localhost`) or points at the API (`…:8000/api`) | set `PUBLIC_BASE_URL=http://<LAN-IP>:3000`, restart the backend, re-open `/passport/<public_id>` (§6) |
| Documents list empty / wrong counts | seed ran in a different working directory than the server | run every command from the repo root (§2) |

## 11. Known gaps at the time of writing

1. **Two operator actions still have no screen control.** `/evidence` carries the claim approvals, the Reconciliation/Calculation actions and the **publish button** (D-046); `/change` carries *Run investigation* and *Apply impact report* (D-044). Still API-only: **document upload** (with the version-confirmation flow) and **manual claim entry** — the degraded-mode path — so those two beats stay in the `curl` column.
2. **Mock product webpage missing** — the corpus has no `seed/mock-site/amb-230.html`; the demo uploads seven documents, not eight (D-024).
3. **Lot-table shape is matched, not general.** The reader recognises a `Numéro de lot` header followed by `lot id` / `%` / `kg CO2e/kg` triplets with two-digit-four-digit lot ids; a differently shaped per-lot table would need its own pattern (D-025).
