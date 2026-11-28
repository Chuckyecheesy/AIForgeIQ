# Demo corpus manifest (seed/)

The live-demo corpus is defined by an **allow-list** of Avonbrook corpus files. Full manifest + mock webpage (`seed/mock-site/amb-230.html`) + synthetic AT fixtures (`tests/fixtures/make_fixtures.py`, P7) land with Phase 2/P7 per `.kilo/plans/1795833626060-aiforgeiq-v0-spec-and-build-plan.md`.

Placeholder seed data created by `python -m backend.seed` (P1): 1 manufacturer — **Avonbrook Precision Works (Example) Inc.** — 1 product — **AMB-230** (customer P/N LH-SB-0230) — and clearly-labeled synthetic fixture documents (`supplier_declaration_v1.pdf`, `product_spec_sheet.pdf`, `manufacturing_record.xlsx`) carrying real sha256 hashes under `UPLOAD_DIR/seed/`.

## Privacy traps (binding — never ingested, never public)

- `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`
- `01_Company/Profile/capability-statement-2026-DRAFT.docx`
- internal ISO memos with PII

Exclusion is enforced by the seed manifest allow-list **before** indexing and asserted by tests (see `specs/document-ingestion.md`, `AGENTS.md`).

## Calculation-beat cost documents (D-026)

The deterministic calculation engine's purchase-cost and sourcing-% inputs come from these real corpus documents, added to the demo allow-list for the calculation beat (the strict P3 `scripts/verify_real_corpus.py` extraction gate stays at its six documents):

- `03_Purchasing/Valdora/Factura_VAL-A-2291.pdf`
- `03_Purchasing/Bayline/BAY-33019.pdf`
- `03_Purchasing/Jorvantek/JVT-CI-26014.pdf`
- `03_Purchasing/Quillmont/QIS-INV-57731.pdf`
- `04_Engineering/BOMs/AMB_Series_Costing_2026.xlsx`

Calculation inputs are operator-entered claims (internal `material_*` field keys) linked to these documents' evidence units; they are never public and never part of the 25-field denominator.
