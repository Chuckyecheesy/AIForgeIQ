# Documentation Audit — Avonbrook Corpus & Project Brief

**Status:** Phase 0 baseline + PDF verification addendum (this document is the first-ever documentation baseline for this repo).
**Sources:** `Avonbrook/` demo corpus (193 files), `AIForgeIQ_Project_Brief_V0_V1.pdf` (10 pp), planning audit in `.kilo/plans/`.

## Audit method & limitations (read this first)

**Stage 1 (planning):** All `.eml`, `.csv`, `.txt`, `EDI`, `.ics` plaintext files (28), all `.docx` (24) and all `.xlsx` (27) were fully read with native document tools. **PDFs (91, incl. the brief) and images (23) could not be inspected during planning** — the planning shell blocked Python/pdftotext. Planning-time PDF facts were therefore *inferences from cross-references in readable files*. The owner's verbatim brief text was treated as verified.

**Stage 2 (this session, Phase 0):** The brief and 9 evidence-critical corpus PDFs were text-extracted with PyMuPDF (1.26.5). Extracted values below are **verified facts** and supersede planning-time inferences where they differ. Anything not yet extracted remains an inference and must not be presented as fact. `docs/decisions-log.md` records the resulting corrections.

**Corpus inventory:** 91 PDF, 27 XLSX, 24 DOCX, 18 EML, 20 JPG, 4 EDI, 3 CSV, 3 PNG, 2 TXT, 1 ICS = 193 files. All content is fictional sample data ("Fictitious company created for the K-Dub Hacks 2026 FABIE challenge tracks").

## Business scenario (Stage 1, fully verified from EML/XLSX)

- Buyer **Lindqvist & Haag GmbH (Bremen)** requests a structured DPP dataset for **AMB-230** (12 points, deadline **2026-10-15**; 400 units on order, their P/N **LH-SB-0230**) — `Avonbrook/02_Sales/LindqvistHaag/DPP_data_request_AMB-230_LH.eml`.
- Follow-up (**2026-10-21**): the 30% recycled-content figure "looks like a typical or average value"; buyer demands **values for the actual aluminium lots + the supplier source document**, and asks which lots will supply the 400 pcs — `RE_DPP_data_lot_level_followup.eml`.
- Manufacturer's existing draft DPP (`Avonbrook/05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx`, 21 rows): product/IDs, HS code 7616.99, materials (6061-T6 angle + 6061-T651 plate, ER4043 filler, 4× M6 A2 screws from Taiwan), **net mass 1.24 kg** (cites the spec sheet), recycled **30%** (typical), carbon **2.1 kg CO2e/kg** (typical), origin "Québec, Canada", and `[TBD]` placeholders for lot ref, welding cert, substances, per-part carbon.

## Conflicts & gaps the platform must surface (each provenance-backed)

| # | Finding | Evidence (file) | Stage-2 verification |
| --- | --- | --- | --- |
| 1 | **Mass conflict:** draft says 1.24 kg "per spec sheet"; spec sheet, drawing, product overview and BOM all state **1.42 kg**. Paul's 1.24 kg is an unsourced transcribing error. | `DPP_Data_Draft_AMB-230_Paul.xlsx` vs `AMB-230_Product_Spec_Sheet.pdf` (p.1, "Mass: 1.42 kg"), `AMB-230-D01_RevA.pdf` (p.1, "MASS: 1.42 kg"), `AMB_Series_Product_Overview.pdf` (p.2, 1.42 kg) | **Verified.** Plan's inference "1.24 ← spec sheet PDF" corrected: the spec sheet PDF states 1.42; the conflict is draft-alone vs four documents. |
| 2 | **Origin contradiction:** draft claims "Québec, Canada" (typical); order confirmation for PO-26-0117 states the May-2026 lot uses **imported billet**; origin tracker's melt/cast column is empty for both aluminium inputs; Alumarel is absent from the CUSMA cert pile (mark: No). | `Alumarel_FR/Confirmation_commande_courriel.eml`, `05_Trade/CUSMA/Origin_Tracker_DRAFT_Kelsey.xlsx` | Verified by addendum: lot **26-0611 billet cast in UAE** (see CU-26-0611 below); cast-country for AMB-230's actual metal is lot-dependent → upstream gap. |
| 3 | **Typical vs lot-level:** buyer explicitly rejects typical values — real-world "supplier-reported fact ≠ product-level claim" case (brief's core evidence rule; enforced via `evidence_scope`). | `RE_DPP_data_lot_level_followup.eml` | Verified; fiche rev2026-05 now makes the rule explicit on paper (see addendum). |
| 4 | **ISO 9001 status:** Avonbrook NOT certified — "in progress" (`ISO_Status_Memo_to_Meg_Nov2026.docx`; capability-statement draft says "we cannot claim ISO 9001 certification"). Supplier Alumarel: ISO 9001 valid per ASL (QC-EX-5521); screws supplier Jorvantek not evaluated / not on ASL. | `06_Quality/ISO_Project/…`, `03_Purchasing/AP/Approved_Supplier_List_2025-11.xlsx` | Stage-1 fact; `Certificat_ISO9001_Alumarel.pdf` itself is an untexted scan (0 chars extracted → unparseable in V0). |
| 5 | **Welder risk:** Ewa Zielinski (AMB-230 TIG per routing) ticket lapsed May-2026 but still assigned; welding-cert `[TBD]` in the draft; WPS WPDS-07 covers steel MIG, not aluminium TIG. | `06_Quality/Records/Training/Training_Matrix_2026.xlsx`, `Routings_AMB-2xx.xlsx`, `WPDS-07_Rev2.pdf` | Stage-1 fact; WPDS-07 PDF not yet extracted (inference from titles/notes — verify before citing in demo). |
| 6 | **Weak evidence:** HS code 7616.99 rests on Wen's informal notes; the draft cites a "costing sheet" that lacks HS codes. CMM uncalibrated → FAI evidence questionable. | `04_Engineering/Specs/Wen_HS_notes.docx`, `AMB_Series_Costing_2026.xlsx`, `Calibration_Register_2026.xlsx`, `FAI_AMB-230_CMM_printout.pdf` | Stage-1 fact on the notes/costing regsiter; spec sheet prints "7616.99 (suggested)" — p.1, **verified**. |
| 7 | **Two fiche-technique editions** (French; Alumarel publishes only in French → multilingual extraction + translation provenance). | `Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf` vs `…_rev2026-05.pdf` | **Verified — the real change-trigger pair (see addendum).** |
| 8 | **Lot-level mill certs** for the real lots: CU-25-0187, CU-26-0611 — lot-level recycled/origin evidence. | `Alumarel_FR/Certificat_usine_CU-25-0187.pdf`, `..._CU-26-0611.pdf` | **Verified — see addendum.** |
| 9 | **Noise:** `99_Misc/` (fantasy hockey, lunch orders, parking memos, promo flyers…), EDI files, tariff/broker emails → classifier must park as irrelevant. | `99_Misc/*`, `05_Trade/EDI/*`, `05_Trade/Broker/*` | Stage-1 fact. |
| 10 | **Privacy traps (never ingest / never public):** `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx` ("INTERNAL DRAFT — DO NOT DISTRIBUTE"), internal ISO memos with PII. Rule: excluded from demo corpus by manifest allow-list; asserted by test. | as listed | Stage-1 fact; binding repo rule (AGENTS.md). |

## PDF verification addendum (Stage 2 — PyMuPDF, values are facts)

| File | Page | Verified content (relevant excerpts) |
| --- | --- | --- |
| `docs/source/AIForgeIQ_Project_Brief_V0_V1.pdf` (from repo root) | 1–10 | Full brief text verified: §2 demo story (35%→20% synthetic), §7 agent tools/boundaries, §8 lifecycle, §9 data model (10 tables), §10 9 endpoints + 4 experiences, §11 AT-001–019, §12 36-hour plan, §14 agent policies, §15 spec-folder recommendation, §16 open decisions. |
| `04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf` | 1 | Avonbrook Precision Works (Example) Inc., 77 Millrace Industrial Road, Stratford, ON. P/N AMB-230; customer P/N LH-SB-0230; drawing AMB-230-D01 Rev A; date 2026-05-10; "TIG-welded aluminium sensor bracket"; HS 7616.99 (**suggested**); 6061-T6 angle 50×50×6 + plate 6 mm (supplier Alumarel, Québec); 4× M6×16 A2 screws; filler ER4043; **mass 1.42 kg**; ~120×80×60 mm; signed Wen Li. |
| `04_Engineering/Drawings/AMB-230-D01_RevA.pdf` | 1 | DWG AMB-230-D01 Rev A, 2026-05-04, drawn W. Li, checked R. Dhaliwal; **mass 1.42 kg**; TIG weld ER4043, fillet 4 mm; BOM: RM-AL-ANG6061 0.95 kg + RM-AL-PL6061 0.47 kg + ER4043 rod 0.03 kg + 4× M6 screws; tolerances ±0.5 machined / ±1.0 fabricated. |
| `04_Engineering/Specs/AMB_Series_Product_Overview.pdf` | 1–2 | Publication 2026-03-01. Marketing claims: "**100% North American supply chain**", "low-carbon **Québec aluminium** (6061-T6)" for AMB-230/240 — **contradicted by CU-26-0611** (UAE-cast billet). Five variants AMB-210…250 with masses 3.95 / 6.4 / **1.42** / 7.1 / 2.55 kg. |
| `Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf` | 1 | Révision **2025-01-15**. Contenu recyclé **typique 30 %**; empreinte carbone typique **2,1 kg CO2e/kg** ("aluminium primaire québécois, hydroélectricité"); alloys 6061-T6 angle 50×50×6 + 6061-T651 plate 6 mm; TIG/MIG with ER4043; composition Si 0.62 / Fe 0.31 / Cu 0.24 / Mn 0.08 / Mg 0.95 / Cr 0.18 / Zn 0.05 / Ti 0.03; Rm 310 MPa, Rp0.2 276 MPa, A 12 %. |
| `Alumarel_FR/Fiche_technique_6061-T6_rev2026-05.pdf` | 1 | Révision **2026-05-20**. Typical values **unchanged** (30 % / 2,1) BUT adds rule: « Les valeurs environnementales doivent être déclarées **par lot** ; les valeurs typiques ne s'appliquent pas aux lots de billettes importées. » + new **« Valeurs environnementales par lot »** table: lot 26-0204 → 30 % / 2,1; **lot 26-0611 → 0 % / 8,6 kg CO2e/kg**; lot 26-0877 → 35 % / 1,9. |
| `Alumarel_FR/Certificat_usine_CU-25-0187.pdf` | 1 | Lot 25-0187, issued 2025-04-20; angle 6061-T6 (120 kg) + plate 6061-T651 (60 kg); **pays de coulée: Canada (Québec)**; extrusion Saint-Hyacinthe (QC); PO-25-0088; invoice FA-25-0102; **contenu recyclé 30 %**; Rm 310 / Rp0.2 276 / A 12. |
| `Alumarel_FR/Certificat_usine_CU-26-0611.pdf` | 1 | Lot 26-0611, issued 2026-05-24; angle only (200 kg); **billet « Coulée aux Émirats arabes unis »** (undisclosed billet supplier); extruded Saint-Hyacinthe; PO-26-0117; invoice FA-26-0418; **contenu recyclé 0 %**; note: exceptional imported-billet supply due to temporary shortage; Rm 305 / Rp0.2 270 / A 11. |
| `Alumarel_FR/Certificat_ISO9001_Alumarel.pdf` | 1 | **0 characters extracted — image scan.** Unparseable in V0 (no OCR): stored, listed, excluded from index, yields no claims. |
| `06_Quality/Manual/Quality_Policy_signed_2025.pdf` | 1 | **0 characters extracted — image scan.** Same treatment as above. |
| `KDubHacks2026_Manufacturing_AI_Participant_FAQ.pdf` | 1–7 | Hackathon logistics only (not a demo document); extracted opportunistically for submission/deadline planning. |

### Change-trigger pair selection (real corpus, live demo)

The real revision pair for the live-demo change event is **`Fiche_technique_6061-T6_rev2025.pdf` → `Fiche_technique_6061-T6_rev2026-05.pdf`**: same logical document (fiche technique 6061-T6/T651, new revision date). The revision does **not** change the typical values; it changes their **applicability** (per-lot rule excluding imported-billet lots) and adds a lot-level table whose lot-26-0611 row (0 % / 8,6) directly matches mill cert CU-26-0611 — the cert for the lot actually ordered in May 2026 (PO-26-0117, the imported-billet order). The agent must conclude: the verified 30% typical claim is no longer defensible for lot-containing product claims; the lot-level story (0%, UAE cast, 8.6 kg CO2e/kg) contradicts it; recommend needs_review with both evidence chains cited.

**Automated acceptance tests still use the synthetic 35%→20% supplier-declaration fixtures (AT-002/007/008) per the owner's demo-grounding decision — the real pair is for the live demo only.**

## L&H 12-point request → DPP field mapping

| L&H point | Maps to block / field(s) | Corpus evidence |
| --- | --- | --- |
| 1 Product identifier | Identity: `product_identifier`, `drawing_revision` | Spec sheet p.1; drawing; draft |
| 2 Manufacturer identification | Identity: `manufacturer` (name+address) | Spec sheet p.1; overview p.1 |
| 3 Material composition (% by mass) | Materials: `main_materials`, `alloy`, `composition`, `filler_metal`, `other_materials` | Spec sheet; drawing BOM; fiche; BOM xlsx |
| 4 Product mass | Materials: `net_mass_kg` | Spec sheet 1.42; drawing 1.42; overview 1.42; **draft 1.24 (conflict)** |
| 5 Recycled content (pre/post-consumer %) | Sustainability: `recycled_content` (+ applicability `evidence_scope`) | Fiche typical 30%; CU-25-0187 lot 30%; CU-26-0611 lot 0% |
| 6 Carbon footprint + method | Sustainability: `carbon_footprint_per_kg`, `carbon_footprint_per_part` | Fiche 2.1 typical; lot 26-0611 8.6; per-part `[TBD]` in draft |
| 7 Origin & upstream metal traceability | Origin: `country_of_manufacture`, `manufacturing_site`, `material_supplier`, `supplier_site`, `country_of_metal_cast` | Overview (Stratford ON); CU certs cast countries; order-confirmation email; origin tracker (gap) |
| 8 Management system / quality certs | Sustainability: `quality_certifications` | ISO memo (in progress); ASL (Alumarel valid, Jorvantek absent) |
| 9 Substances of concern | Sustainability: `substances_of_concern` | `[TBD]` in draft (gap) |
| 10 Repair & disassembly | Sustainability: `repairability_disassembly` | Nothing on file (gap) |
| 11 End-of-life recyclability | Sustainability: `end_of_life_recyclability` | Fiche implies recyclable alloy; no formal declaration (gap) |
| 12 Supporting evidence per value | Enforced globally: every claim carries evidence IDs + document version + page refs | — (platform behavior) |

## Reuse plan (demo blocks → primary files)

- **Identity:** `AMB-230_Product_Spec_Sheet.pdf`, `AMB_Series_Product_Overview.pdf`, mock webpage (`seed/mock-site/amb-230.html`, built in Phase 1), `AMB_Series_Engineering_BOMs_2026.xlsx` (AMB-230 tab). Manufacturer: Avonbrook Precision Works (Example) Inc., 77 Millrace Industrial Rd, Stratford ON.
- **Materials:** engineering BOM xlsx; fiche PDFs (rev2025 + rev2026-05); drawing; Paul's DPP draft xlsx.
- **Origin/Manufacturing:** `Origin_Tracker_DRAFT_Kelsey.xlsx`, `AMB-230-D01_RevA.pdf`, `Routings_AMB-2xx.xlsx`, Alumarel order confirmation EML.
- **Sustainability:** CU mill certs (25-0187, 26-0611), fiche PDFs, quality-policy + ISO files (scans → unparseable path), `Quality_Policy_signed_2025.pdf` (unparseable), Alumarel ISO cert (unparseable scan — ISO status flows from ASL/memo text sources).

## Demo-corpus allow-list boundary

The seed manifest (`seed/`, Phase 1) defines the ingestible corpus. `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, and internal ISO memos are excluded by allow-list, not by deletion — they remain in the repo directory but are never ingested, never indexed, never publicly projected. A test asserts their exclusion and scans public API responses for internal-note markers ("DO NOT SHARE", "INTERNAL").

## Open verifications deferred to Phase 1

- Remaining 78 corpus PDFs not yet extracted (the demo only needs the 9 above + mock page; extract others opportunistically during fixture prep).
- WPDS-07 welding-spec text (supports conflict #5; extract before citing in demo script).
- XLSX values used in fixtures (BOM mass 1.42 tab row, routing welder assignment, origin-tracker empty columns, training-matrix lapse) were Stage-1-read; assert them in Phase 1 before freezing the demo script.
