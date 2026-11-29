# Spec — Testing & Acceptance (correctness definition, build timeline, completion checklist)

## 1. Build timeline (hard cutoff Sun 2026-11-29 12:00; ~36 h window from Phase‑1 start)

Ordered per `docs/decisions-log.md` D-006. Checkpoints are hard gates: report actual commands and results at each. Hours are budgets, not promises; when over budget, apply the D-006/D-012 cut order (**`/api/ask` feature first** → Chroma→BM25-only → agent 6→2 iterations → UI polish; **never cut**: approval gate, allow-list projection, provenance, versioning, QR).

| Phase | Budget | Scope | Checkpoint gate (done = all items pass) |
| --- | --- | --- | --- |
| P0 Docs | done | spec corpus + audit + decisions log (committed `9c86dd4`) | all 16 deliverables exist, brief §14 policies recorded verbatim |
| P1 Skeleton & data spine | 0–3 h | monorepo, uv backend, Next.js frontend, SQLAlchemy models, seed, upload endpoint, CORS | `uv sync`, `uv run pytest` (skeleton tests), `uv run ruff check .`, `npm run lint && npm run build` all green; app runs locally (:8000 health OK, :3000 renders, upload→version row created); `python -m backend.seed` creates manufacturer+product+fixture docs |
| P2 Parsing & retrieval | 3–7 h | PDF/XLSX/webpage/plaintext extractors, evidence units, Standard RAG (Chroma+BM25+RRF+standard reranker+ContextSelector) | corpus docs stored+versioned; retrieval returns reranked units **with zero providers configured and the `JEV_*` family unset**; same-bytes re-upload rejected; unparseable scan parked; per-sheet XLSX provenance |
| P3 Extraction & evidence | 7–12 h | LangGraph ingestion, classify+PII gate, structured extraction, evidence links, validation | AMB-230 real corpus yields claims tracing to real passages; conflicts (1.24 vs 1.42 kg) + gaps ([TBD]) + applicability flags surface; French provenance intact; `POST /process` async + pollable |
| P4 Review, passport, QR | 12–17 h | approve/reject/edit, manual entry, conflict resolution, publish gate, immutable snapshots, QR | human approval → passport v1; republish → v2 same `public_id`; QR PNG decodes to public URL; AT-013/015/016 green |
| P5 Change Impact Agent | 17–22 h | version detection on upload, LangGraph agent loop, impact report, deterministic needs_review flip | upload fiche rev2026-05 → confirmed new version → agent finds dependent recycled-content claim citing both evidence chains; AT-007–012 green |
| P6 Frontend integration | 22–28 h | 4 experiences wired, processing activity, trace UI, completeness widget | full workflow usable from browser only (upload→process→review→publish→scan); deleted-provider parity path clickable |
| P7 Tests, acceptance, rehearsal | 28–36 h | AT-001–016 automated, demo script, README runbook, rehearsal | `scripts/demo.sh` end-to-end **twice in a row**; demos rehearsed with `LLM_PROFILE=openrouter` (+ optional `JEV_PROFILE=jev` **iff** TypeSafe docs were verified) and with `off` plus a **`JEV_*`-unset run**; all commands of record green |

## 2. Definition of correctness (what "done" means, concretely)

A build is correct when **all** of the following hold:

1. **Commands of record pass cleanly:**
   - `cd backend && uv run pytest` — all tests pass, 0 failures.
   - `cd backend && uv run ruff check .` — zero findings.
   - `cd frontend && npm run lint` — zero errors; `npm run build` — succeeds.
2. **AT coverage:** AT-001 through AT-016 each map to a green automated fixture-based test per `specs/requirements.md` (AT-014 additionally manual-scanned in rehearsal; AT-017–019 are V1-docs-only). Fixture story: synthetic supplier declaration v1 35% → v2 20% (+ product spec, manufacturing record), generated deterministically by `tests/fixtures/make_fixtures.py` (fpdf2/openpyxl/static HTML — no hand-committed binaries). **Reconciliation + calculation (D-026):** AT-020…AT-032 map to `tests/test_at020_032_reconciliation_calculations.py` (reconciliation taxonomy, 5-action audit, deterministic engine, recalc/supersede, conflict flagging, actor guard, passport calculated field + isolation). **Cross-document change events (D-048):** AT-033/AT-034 are specified in `specs/requirements.md` and not yet implemented — the contract lands with the cross-document follow-up (deterministic recency, event kind, report validation, flip scope, **adoption path**: `approve` the newer document's own claim + `reject` the superseded one, or one `resolve`, never `override` on the older claim because it keeps that claim's source version; and the two end states: `resolved` only after every affected claim is decided, `basis="none"` closing through the human acknowledgement route (`POST /api/change-events/{id}/resolve`, reason required) with no flip and no dependence on a `claim_conflicts` row). They are recorded here so the gap is a tracked obligation, not a passing suite.
3. **Invariant tests** (from `specs/database-schema.md`, `claim-lifecycle.md`, `document-ingestion.md`): immutability of `document_versions`/`evidence`/`passport_versions` (no UPDATE/DELETE path exists); sha256 dedup on identical re-upload; status transitions only via human endpoints; append-only history on every transition; publish gate blocks while any block lacks a verified claim; public projection serves latest snapshot for the stable `public_id` and contains only allow-listed content.
4. **Degraded-mode parity (R12):** an end-to-end test runs the manual path (manual claim entry → approve → publish) with `LLM_PROFILE=off` and `JEV_PROFILE=rule` **and a second run with the entire `JEV_*` family unset**; both pass.
5. **Determinism policy:** tests never touch the network. MockLLM, RuleGrader, and fixture generation are deterministic (same input → same output). Any Jev/OpenRouter integration is exercised only under explicitly opted-in profiles and never required for green CI.
6. **Privacy assertions:** demo corpus constructed from the seed manifest allow-list only; test asserts `HR_export_contacts_DO_NOT_SHARE.xlsx` + `capability-statement-2026-DRAFT.docx` are not ingested; public API response bodies are scanned and contain no internal-note markers ("DO NOT SHARE", "INTERNAL") and no PII-trap content.
7. **E2E acceptance:** one integration test runs upload→process→claims→approve→passport on fixtures; `scripts/demo.sh` completes the full story twice consecutively without manual repair, in provider-rich and degraded profiles.
8. **Standard RAG suites (D-010/D-011/D-012):** `test_standard_reranker_deterministic` (same input ⇒ same output; pure-function property) · `test_fusion_vs_rerank_separation` (construct a lexical-miss/semantic-hit case where RRF order and StandardReranker order differ — the reranker is an independent scorer, guards the "fusion ≠ reranking" rule) · `test_no_jev_init_when_disabled` (run ingestion→retrieval→ask with `JEV_PROFILE=rule` and with the entire `JEV_*` env unset, monkeypatching any HTTP-client constructor to raise; nothing in the pipeline constructs a Jev client — R15) · `test_context_token_budget` (whole-unit fills, reranked order respected, budget respected, top-1 always present, deterministic across runs) · `test_ask_grounded_citations` (MockLLM: every cited evidence ID exists, belongs to the product scope and is within the selected context set; fabricated-ID citations are stripped by the deterministic server guard) · `test_ask_provider_off` (`LLM_PROFILE=off` → search-parity payload `answer:null, result:"provider_off"`). The retrieval suites land with P2; the ask suites land with the late `/api/ask` phase.

## 3. AT → phase coverage matrix (when each acceptance becomes executable)

| Phase | Acceptance available/green |
| --- | --- |
| P1 | none (infrastructure smoke only) |
| P2 | AT-003 partial (provenance units exist) |
| P3 | AT-001, AT-002, AT-003, AT-004, AT-005 (+ privacy suite) |
| P4 | AT-006, AT-013, AT-015, AT-016 (+ degraded-mode E2E) |
| P5 | AT-007, AT-008, AT-009, AT-010, AT-011, AT-012 |
| P6 | (manual browser verification replaces manual steps; all ATs still green) |
| P7 | AT-014 (+ manual phone scan in rehearsal); full rehearsal |

## 4. Final pre-event checklist

- [ ] All phases' gates pass; commands of record green; changes logged in `docs/decisions-log.md`
- [ ] Rehearsal matrix included one full run with the entire `JEV_*` env family unset (Standard RAG only — R15 proof)
- [ ] Demo DB snapshot cached before showtime (fallback if a provider is flaky); MockLLM profile rehearsed for the same reason
- [ ] `PUBLIC_BASE_URL` set to LAN IP; QR scanned from a real phone during rehearsal
- [ ] Corpus-subset demo uploaded in under 3 minutes; noise file parks visibly; fiche rev2026-05 change trigger live
- [ ] Privacy traps visibly absent from every public surface
- [ ] V1 (`specs/v1/`) untouched by any V0 code
