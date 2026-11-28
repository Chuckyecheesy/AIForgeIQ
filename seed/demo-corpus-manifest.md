# Demo corpus manifest (seed/)

The live-demo corpus is defined by an **allow-list** of Avonbrook corpus files. Full manifest + mock webpage (`seed/mock-site/amb-230.html`) + synthetic AT fixtures (`tests/fixtures/make_fixtures.py`, P7) land with Phase 2/P7 per `.kilo/plans/1795833626060-aiforgeiq-v0-spec-and-build-plan.md`.

Placeholder seed data created by `python -m backend.seed` (P1): 1 manufacturer — **Avonbrook Precision Works (Example) Inc.** — 1 product — **AMB-230** (customer P/N LH-SB-0230) — and clearly-labeled synthetic fixture documents (`supplier_declaration_v1.pdf`, `product_spec_sheet.pdf`, `manufacturing_record.xlsx`) carrying real sha256 hashes under `UPLOAD_DIR/seed/`.

## Privacy traps (binding — never ingested, never public)

- `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`
- `01_Company/Profile/capability-statement-2026-DRAFT.docx`
- internal ISO memos with PII

Exclusion is enforced by the seed manifest allow-list **before** indexing and asserted by tests (see `specs/document-ingestion.md`, `AGENTS.md`).
