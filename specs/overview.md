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

1. **Upload & watch** (Knowledge Workspace): upload engineering BOM xlsx, product overview PDF, product spec sheet PDF, drawing PDF, fiche technique rev2025, CU-25-0187 mill cert, mock product webpage, and Paul's DPP draft xlsx. Each creates an immutable versioned document; background processing shows classification + extraction + evidence-linking activity. Noise shielding: demo includes one irrelevant file (e.g. `99_Misc` flyer) → auto-parked with reason.

2. **Evidence Intelligence:** extracted claims trace to real passages with page refs. Surfaced conflicts/gaps drop out automatically:
   - **Conflict:** net mass — draft says 1.24 kg vs 1.42 kg on spec sheet, drawing, overview, BOM.
   - **Typical vs lot:** recycled content 30% is supplier-**typical** (fiche rev2025) — applicability tag shown; buyer's email demanding lot-level values is on file.
   - **Gaps:** `[TBD]` welding cert / substances / per-part carbon; `country_of_metal_cast` unresolved (origin tracker empty; CU-25-0187 says Canada for lot 25-0187, the May-2026 order confirmation hints imported billet → needs_review).

3. **Review & publish** (Review Center): operator resolves the mass conflict (approve 1.42 kg citing spec sheet p.1; reject 1.24 kg with reason — both kept in history), rejects weak or inapplicable claims, verifies what satisfies the buyer's 12 points. Completeness widget shows verified-fields %; gate: every block ≥1 verified claim. Operator presses **Publish** → immutable passport v1 + QR.

4. **Buyer beat:** scan QR (phone) → public passport: verified allow-listed fields only, completeness %, source names/types/page refs via **Source & Gap X-Ray toggle**, explicit status disclosures (ISO 9001: in progress; lot questions pending). No internal snippets, no private documents.

5. **Change!** Upload `Fiche_technique_6061-T6_rev2026-05.pdf` → platform detects it is a **new version** of the already-ingested fiche (human confirms). The **Change Impact Agent** runs autonomously (≤6 read-only investigations): compares revisions → finds typical values unchanged BUT new per-lot rule + lot table → retrieves old/new evidence (rev2025 vs rev2026-05, CU certs) → identifies the dependent verified claim (recycled content 30%) and the inapplicability (imported-billet lot 26-0611: 0% / 8.6 kg CO2e/kg per CU-26-0611) → emits a structured, evidence-ID-cited **impact report** (with uncertainty + recommended actions). A **deterministic service** flips the affected claim to `needs_review` and drops it from the public projection until re-approval (AT-012 holds).

6. **Human decides:** operator reads the investigation trace + impact report, approves the corrected lot-level statement → **re-publish** creates passport v2. QR (same `public_id`) now serves v2 — buyers holding old prints are never stranded.

**Degraded-mode fallback beat:** run the same flow with `LLM_PROFILE=off` — once with `JEV_PROFILE=rule` and once with the **entire `JEV_*` env family unset** — manual claim entry → approve → publish still works (rehearsed all ways). ATs use the synthetic 35%→20% fixture pair; this beat sheet uses the real corpus (see `docs/documentation-audit.md`).

## Trace to acceptance

Every numbered beat maps to AT items (see `specs/requirements.md`): beats 1–2 → AT-001…005; beat 3 → AT-006; beats 5–6 → AT-007…013; beat 4 → AT-014/015; agent boundaries → AT-016.
