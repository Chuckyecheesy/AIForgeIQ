# Spec — Overview

## Product vision

AIForgeIQ transforms scattered manufacturing knowledge into evidence-backed product claims and buyer-facing Digital Product Passports. Its autonomous **Change Impact Agent** investigates how new or revised documents affect previously approved claims. Positioning: AIForgeIQ doesn't just understand what a manufacturer knows today — its agent investigates how new information changes what the manufacturer can confidently communicate tomorrow.

Three intelligences: **Document** (structure scattered information), **Evidence** (connect claims to traceable passages; surface conflicts/gaps), **Change Impact** (autonomous investigation of what new information changes).

## V0 scope (local-first hackathon prototype; brief §3–4)

- **In scope:** one manufacturer tenant (Avonbrook Precision Works (Example) Inc.), one product (AMB-230), document upload/versioning (PDF/XLSX/webpage/plain-text), classification, structured extraction with provenance, Standard RAG retrieval (BM25 + semantic + RRF + standard reranking) with optional RAG-Jev enhancement, claim lifecycle with human-only approval, deterministic completeness, immutable passport versions with public allow-list projection + QR, autonomous change-impact agent (read-only, recommends only).
- **Out of scope (brief §4):** multi-tenant production service, ERP integrations, supplier portal, online procurement, automated CUSMA/tariff/regulatory determinations, autonomous approval/publication, AWS Lambda/S3 implementation, OCR (image-only documents park as unparseable).
- **Excluded hard privacy rule:** `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, internal ISO memos with PII. Never ingested, never public; seed-manifest allow-list enforced, tested.

## Demo beat sheet (end-to-end, real corpus; ≈8 minutes)

**Act 0 — Setup (pre-loaded):** product AMB-230; manufacturer Avonbrook Precision Works (Example) Inc.

1. **Upload & watch** (Knowledge Workspace): upload the **seven** corpus documents that exist on disk — `04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf`, `04_Engineering/Drawings/AMB-230-D01_RevA.pdf`, `04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx`, `03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf`, `03_Purchasing/Alumarel_FR/Certificat_usine_CU-25-0187.pdf`, `05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx`, `04_Engineering/Specs/AMB_Series_Product_Overview.pdf`. Each creates an immutable versioned document; background processing shows classification + extraction + evidence-linking activity. Noise shielding: one irrelevant file — `99_Misc/Fantasy_Hockey_Pool_2025-26.xlsx` (or `99_Misc/Holiday_Party_2025.eml`) → auto-parked as `noise`, reason "no product-relevant content detected". Note: the mock product webpage named in earlier drafts (`seed/mock-site/amb-230.html`) does not exist in the corpus yet; when it lands it becomes the eighth upload (`docs/decisions-log.md` D-024).

2. **Evidence Intelligence:** extracted claims trace to real passages with page refs. Surfaced conflicts/gaps drop out automatically:
   - **Conflict:** net mass — draft says 1.24 kg vs 1.42 kg on spec sheet, drawing, overview, BOM.
   - **Typical vs lot:** recycled content 30% is supplier-**typical** (fiche rev2025) — applicability tag shown; buyer's email demanding lot-level values is on file.
   - **Gaps:** `[TBD]` welding cert / substances / per-part carbon; `country_of_metal_cast` unresolved (origin tracker empty; CU-25-0187 says Canada for lot 25-0187, the May-2026 order confirmation hints imported billet → needs_review).

3. **Review & publish** (Review Center): operator resolves the mass conflict (approve 1.42 kg citing spec sheet p.1; reject 1.24 kg with reason — both kept in history), rejects weak or inapplicable claims, verifies what satisfies the buyer's 12 points. Completeness widget shows verified-fields %; gate: every block ≥1 verified claim. Operator presses **Publish** → immutable passport v1 + QR.

4. **Buyer beat:** scan QR (phone) → public passport: verified allow-listed fields only, completeness %, source names/types/page refs via **Source & Gap X-Ray toggle**, explicit status disclosures (ISO 9001: in progress; lot questions pending). No internal snippets, no private documents.

5. **Change!** Upload `Fiche_technique_6061-T6_rev2026-05.pdf` → platform detects it is a **new version** of the already-ingested fiche (human confirms). The **Change Impact Agent** runs autonomously (≤6 read-only investigations): compares revisions → finds typical values unchanged BUT new per-lot rule + lot table → retrieves old/new evidence (rev2025 vs rev2026-05, CU certs) → identifies the dependent verified claim (recycled content 30%) and the inapplicability (imported-billet lot 26-0611: 0% / 8.6 kg CO2e/kg per CU-26-0611) → emits a structured, evidence-ID-cited **impact report** (with uncertainty + recommended actions). A **deterministic service** flips the affected claim to `needs_review` and drops it from the public projection until re-approval (AT-012 holds).

**Second change shape — two documents, not two revisions (D-048):** the same machinery also answers the corpus's origin contradiction. `AMB_Series_Product_Overview.pdf` (published 2026-03-01) advertises a "100% North American supply chain" and Québec aluminium; mill certificate `CU-26-0611` (issued 2026-05-24) records billet cast in the UAE for the lot actually ordered. Different documents, one product, one field, no edit anywhere. Deterministic code orders them by document date, the agent retrieves both evidence chains and reports the contradiction plus the open question (which lot supplies the 400 units?), and the deterministic flip returns the older **verified** origin claim to `needs_review`. The newer document's value is a proposal, not a verification — the operator still decides, and nothing merges the overview into the certificate. If neither document can be shown newer (same date, same reliability), the report says so and recommends review instead of quietly preferring one.

6. **Human decides:** operator reads the investigation trace + impact report, approves the corrected lot-level statement → **re-publish** creates passport v2. QR (same `public_id`) now serves v2 — buyers holding old prints are never stranded.

**Degraded-mode fallback beat:** run the same flow with `LLM_PROFILE=off` — once with `JEV_PROFILE=rule` and once with the **entire `JEV_*` env family unset** — manual claim entry → approve → publish still works (rehearsed all ways). ATs use the synthetic 35%→20% fixture pair; this beat sheet uses the real corpus (see `docs/documentation-audit.md`).

**Cost & calculation beat (D-026):** after the origin beats, the operator enters purchase line items (internal `material_*` claims) linked to the real cost documents (`Factura_VAL-A-2291.pdf`, `BAY-33019.pdf`, `JVT-CI-26014.pdf`, `QIS-INV-57731.pdf`, `AMB_Series_Costing_2026.xlsx`). The deterministic engine computes `material_purchase_cost` (Σ quantity × unit price, normalized to CAD) and `sourcing_by_country_pct` (share of purchase value by cast country) — internal-only, never public — and `carbon_footprint_per_part` (`carbon_footprint_per_kg` × `net_mass_kg`), which fills the `[TBD]` gap on the passport with an "estimated (calculated)" disclosure. Approving a changed source value (e.g. a corrected invoice price) automatically recalculates dependents: a new `calculations` row is inserted, the prior approved row is stamped `superseded`, and a composition that does not sum to 100 is flagged `conflict` for human review rather than silently chosen. Every approval (accept / override / reject / request evidence / defer) writes an append-only audit record.

## Storyline (visual)

Same story as the beat sheet above, drawn as an arc: one product, one operator, one buyer holding an old print, and one revised supplier document that changes what may be said.

### Who is in the story

| Role | Wants | What stands in the way |
| --- | --- | --- |
| **Operator** (implicit single manufacturer user) | To answer a buyer's questions without guessing, and to stop answering the same questions by hand | Values scattered across engineering, supplier and marketing documents, one of them a draft that cites a mass nobody else states |
| **Buyer** (public visitor with the QR) | A number they can defend in their own file | Numbers with no source, and a printed passport that quietly goes stale |
| **Supplier** (fiche author, mill cert) | To state typical values, and to attach conditions to when they apply | Revision 2026-05 adds a per-lot rule and a lot table the buyer never sees |
| **Change Impact Agent** | To investigate what the new version changes — read-only | It may recommend, never decide; the flip and the publish are not its to make |

### The arc

```mermaid
timeline
    title AIForgeIQ storyline - one product, eight minutes
    section Act 0 - Setup
        Pre-loaded : AMB-230 selected
                   : Manufacturer Avonbrook Precision Works (Example) Inc.
    section Act 1 - Knowledge
        Upload : Seven corpus documents become seven immutable versions
               : One noise file parks itself with a visible reason
        Processing : Strip narrates classify, extract and evidence-link per version
    section Act 2 - Evidence
        Tension : Net mass splits 1.24 kg in the draft against 1.42 kg in four documents
                : Recycled 30 percent is supplier-typical, not this product's value
                : Gaps stay gaps - welding cert, substances, per-part carbon
    section Act 3 - Trust
        Decision : Operator approves 1.42 kg from the spec sheet
                 : Rejects 1.24 kg with a reason, both kept in history
        Publish : Every block holds a verified claim, so the gate opens
                : v1 snapshot plus QR, immutable from this moment
    section Act 4 - Buyer
        Proof : Buyer scans the QR on a phone
              : Verified fields only, with disclosure chips and completeness
              : X-Ray reveals source titles and page refs, never internals
    section Act 5 - Change
        Arrival : Revised fiche arrives, operator confirms it as a new version
                : Agent investigates read-only, at most six iterations
        Reveal : Typical values unchanged, but a per-lot applicability rule appeared
               : Lot 26-0611 reads 0 percent recycled and 8.6 kg CO2e per kg
               : Mill cert CU-26-0611 records UAE-cast billet
    section Act 6 - Decision
        Consequence : Deterministic service flips the claim to needs_review
                    : Passport drops the value and discloses it as under review
        Resolution : Operator approves the lot-level statement
                   : Publication v2 behind the same public_id
                   : The buyer's old print now resolves to the corrected passport
```

### Story spine

```mermaid
flowchart LR
    S1["Once upon a time<br/>a bracket's truth lived in seven documents<br/>and a draft nobody could verify"] --> S2["Every day<br/>the operator answered buyers by hand<br/>and guessed which document won"]
    S2 --> S3["Until one day<br/>a revised fiche landed silently<br/>changing who the 30 percent applied to"]
    S3 --> S4["Because of that<br/>the platform paired the versions and the agent<br/>found the per-lot rule and the lot table"]
    S4 --> S5["Because of that<br/>deterministic code pulled the stale claim<br/>out of the public projection"]
    S5 --> S6["Because of that<br/>the buyer scanning the same QR<br/>never read a number that was no longer true"]
    S6 --> S7["Until finally<br/>the operator approved the lot-level statement<br/>and v2 went live behind the same public_id"]
```

The arc turns once, at Act 5: the story is not "the AI wrote the passport", it is "new information changed what could be claimed, and the answer still had a source."

## Trace to acceptance

Every numbered beat maps to AT items (see `specs/requirements.md`): beats 1–2 → AT-001…005; beat 3 → AT-006; beats 5–6 → AT-007…013; beat 4 → AT-014/015; agent boundaries → AT-016.
