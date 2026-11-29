# Spec — Document Ingestion

## Supported formats (V0)

| Format | Parser | Evidence locator |
| --- | --- | --- |
| PDF | PyMuPDF page text blocks | `page` + char offsets within page text |
| XLSX | openpyxl | `sheet` + `row`/`col` (cell-level) |
| Webpage | httpx fetch of `seed/mock-site/amb-230.html` (served statically in demo) | `url` + text offsets |
| Plaintext (eml/txt/csv — optional fallback) | stdlib | `line` offsets |
| Image-only/scanned PDFs | none (no OCR in V0) | — |

Unparseable outputs (0 extractable chars) still create `document_versions` + evidence-free listing with `ingest_status=unparseable`; excluded from index; no claims. (Real examples: `Certificat_ISO9001_Alumarel.pdf`, `Quality_Policy_signed_2025.pdf`.)

Bytes that are not text at all — a mislabelled JPEG, a truncated archive, an old `.xls` that is an image — are a different terminal state: `ingest_status=parked`, `relevance=unsupported`, `parked_reason` naming the evidence (`binary content (NUL bytes — not a text document)`, `undecodable content (N control bytes…)`, or `binary content (NUL bytes in extracted text)` when a parser hands back a NUL). There is nothing to extract, and Postgres rejects NUL in a text column, so the version is parked with its reason and its bytes stay recorded rather than the ingestion failing mid-insert; no evidence rows and no claims are written. UTF-16 text is a text document: its BOM is honoured, so it parses instead of being mistaken for binary.

## Upload & immutable versioning

1. `POST /api/documents/upload` (multipart) → compute `sha256`. Identical bytes to an existing version → 200 **already_ingested** (no new row).
2. Logical-document matching: `normalized(title) + doc_type + counterparty` normalized; exact doc match with different sha256 → response `needs_confirmation`; operator re-posts with `confirm_as_new_version=true` → new `document_versions` row (version_no + 1) + `change_events` row (`kind=revision`, `pending_confirmation` → investigation queue). Human confirmation is the only path to a version pairing (no silent auto-merge).
   - A file with **no** title match is a different document, not a version: it starts at `version_no=1` and creates no change event. If it later disagrees with an already-ingested document on a product field, that is the **cross-document** change path (`specs/autonomous-change-impact-agent.md`, D-048) — never a version pairing, and never a silent merge of the two documents.
3. Bytes stored at `UPLOAD_DIR/<version_id>_<filename>`; `storage_key` in DB. Insert-only; never mutated; deletion not offered in V0.

## Chunking & evidence units

- PDF: page → concatenated text blocks; evidence unit granularity = page-level passage (contiguous char range) with `{"page": n, "char_start": i, "char_end": j}` + `unit_hash`.
- XLSX: per sheet; evidence unit granularity = cell or row range (`{"sheet": "AMB-230", "row": 14, "col": "C"}`). Multi-product workbook rule: **index per sheet** (all five AMB tabs classified + indexed) — but extraction is product-scoped; sheets for other products (AMB-210/220/240/250) never yield claims for the AMB-230 product record.
- Webpage: visible text with `url` locator.
- Verbatim rule: `evidence.text` is the exact original text (French kept verbatim); `evidence.text_en` may carry a normalized translation. Claims may cite normalized values, but provenance always points at the verbatim unit — never paraphrased away.
- **A value keeps the lines its document wrapped.** A label's value is the run of lines up to a finished sentence, a bullet, a known label or a stop label; taking only the first line truncated the AMB-230 material description at "…(6061-T6) for" (D-040).
- **A spreadsheet value inherits its row's scope.** The scope tag is read from the value *and* the row's trailing cells (source, status, comment): a row whose comment says "typical value", or whose source names a supplier datasheet ("Alumarel fiche technique"), is `supplier_typical` — never `product_level`. This is the draft DPP's recycled content and carbon footprint, which copy the supplier's typical figures (D-040, `specs/claim-lifecycle.md` applicability rules).
- **Per-lot tables are lot-scoped rows, never one scalar:** a `Numéro de lot` / `Lot number` header followed by `lot id` / `recycled %` / `carbon kg CO2e/kg` triplets yields one `supplier_lot` claim per row per field, with the lot id kept in `extraction_meta.lot` and the verbatim row as provenance. The table's header labels are consumed by the lot reader and never produce a field value (a lot id must not become a quantity). A value that happens to equal the supplier-typical value is still its own claim: lot identity, not just scope, separates rows.

## Classification, noise & PII rules

- Every parsed document gets `doc_type` + `relevance`. Noise (fantasy hockey, lunch orders, promo flyers, EDI/tariff/broker files in demo) → `relevance=noise`, `parked_reason` set, **not indexed** for claims, but listed (with reason) so the operator sees nothing vanished.
- **Privacy deny-list runs before indexing:** the seed manifest allow-list defines the ingestible corpus; `99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`, `01_Company/Profile/capability-statement-2026-DRAFT.docx`, internal ISO memos are excluded (`relevance=privacy_blocked`, no bytes stored, no index) — enforced by test, and public responses are scanned for internal-note markers.
- French: `language=fr` docs get extraction prompts in French→English (value normalized, original text pinned as evidence; UI shows both).

## Gap policy

`[TBD]`, blank, "to confirm", "?" in a candidate slot ⇒ produces a **gap signal** annotation on `field_key` (claim with `is_gap=true` payload or `status=needs_review` + gap reason), never a claim value. (Real examples in Paul's draft: lot ref, welding cert, substances, per-part carbon.)

## Background processing

Upload → `queued`. `POST /api/products/{id}/process` writes one durable `processing_jobs` row per queued version; a lease-holding consumer (in-app by default, or `backend.app.worker`) runs parse → extract → link for each, so a restart resumes instead of losing the run (D-057); `ingest_status` machine: `parsing|extracting|linking|complete|failed|unparseable|parked`. Errors captured to `ingest_error`; no partial overwrites (insert-only model).
