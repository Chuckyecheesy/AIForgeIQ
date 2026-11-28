# Spec — RAG Pipeline (RAG-Jev)

**Naming rule (binding):** the retrieval subsystem is always written **RAG-Jev**; the classification model alone is **Jev**. Env vars (`JEV_API_URL`, `JEV_API_KEY`, `JEV_PROFILE`) configure the *model provider*. See `docs/decisions-log.md` D-003.

## Definition (owner-confirmed)

RAG-Jev is a Retrieval-Augmented Generation (RAG) architecture that uses Jev — a non-generative "System One" classification model from TypeSafe AI — to **filter, rerank, and gate retrieved context before an LLM generates an answer**. Jev evaluates inputs against defined questions in parallel and returns **calibrated probabilities across typed judgment formats — Choice, Score, and Noul** — to cut latency and cost vs. full LLMs for intermediate pipeline decisions.

## V0 stack (local-first)

1. **Candidate generation (parallel, pure-local):**
   - BM25 — rank-bm25 over chunked evidence units.
   - Dense — sentence-transformers `all-MiniLM-L6-v2` embeddings in persistent **Chroma** collection; metadata filtering on `document_id`, `product_id`, `doc_type`, `locator_type`, `language`.
   - Fusion — **RRF** (k=60) across both result lists.
2. **RAG-Jev gate (JSI, env-switched):**
   - `JEV_PROFILE=jev` — remote Jev over `JEV_API_URL` w/ `JEV_API_KEY`. **IMPORTANT: verify actual endpoint/auth/response schema against official TypeSafe AI docs before implementing.** Do NOT fabricate the contract; never assume Jev is on OpenRouter. Implementation lands only after verification; RuleGrader ships first in the same interface position.
   - `JEV_PROFILE=rule` (default) — deterministic **RuleGrader** implementing the same interface.
3. **Gate questions:** relevance filter (Choice), context-support grading (Score), claim-applicability judgment (Noul/Choice: product_level vs supplier_lot vs supplier_typical).

## RuleGrader fallback (deterministic)

Same high-level JSI: given `(question, context_units, candidate_values)`:
- **Relevance choice (Choice):** token-overlap score ≥ threshold (e.g. field-key synonyms vs unit text both normalized; plus locator-type weighting). Output as calibrated-probability-shaped list `[{"choice":…, "prob":…}]`.
- **Support score (Score):** lexical+semantic hybrid: entity/number matching (`regex` year/percent/mass + fuzzy match ratio) about the unit text vs candidate value → score in [0,1] mapped to supports|contradicts|insufficient via fixed cut lines.
- **Noul-style open judgments:** bounded heuristics (absence-of-lot-evidence → "unknown applicability" outcome), never invented claims.
- Deterministic per input (pure function of magnitudes — no randomness) so tests are reproducible; recorded as `assessed_by=rulegrader`.

## Integration points in ingestion/extraction

- Extraction graph candidate claims retrieve supporting/conflicting units via RRF, then gate with Jev/RuleGrader to decide supports/contradicts/insufficient.
- Evidence Intelligence feedback loop: operator decisions write `claim_evidence.assessment` overrides (operator judgment outranks model).
- Change Impact Agent uses the same retrieval stack (its read-only tools call RAG-Jev underneath).

## Persistence

Chroma collection persisted at `data/chroma`; BM25 index rebuilt on startup from stored evidence units (they are the source of truth). Re-indexing a new document version inserts new units only; an old version's units (immutable) stay retrievable for change-impact comparisons.

## Cut order (from plan Part F)

If time-crunched: drop the Chroma/semantic leg → BM25-only join is a supported degraded configuration. The gate itself (Jev/RuleGrader) must not be cut (it's the differentiator surface).

## Open decision (V1)

Persistent tenant-scoped retrieval, evaluation and re-indexing lifecycle → `specs/v1/production-architecture.md` (docs only; no implementation in V0).
