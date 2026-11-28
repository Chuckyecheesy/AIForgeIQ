# Spec — RAG Pipeline — Standard RAG (default) with optional RAG-Jev enhancement

**Naming rule (binding; user-confirmed 2026-11-28, `docs/decisions-log.md` D-010):**
- The **default retrieval subsystem is "Standard RAG"** — BM25 + vector hybrid retrieval, RRF fusion, standard rerank, deterministic context selection. It works with zero remote providers and with the entire `JEV_*` environment family unset.
- **"RAG-Jev" names only the optional Jev-enhanced configuration** (Jev rerank + Jev judge active, `JEV_PROFILE=jev`).
- **"Jev" is the model** (TypeSafe AI classification model), nothing else.
- Never write "Jev-RAG", "JEV RAG", or "jev-rag" (the task brief's phrasing is not adopted).

## Definition of the optional enhancement mode (owner-confirmed, historical definition retained)

The following owner-confirmed definition describes the **optional RAG-Jev enhancement mode**, not the default pipeline:

> RAG-Jev is a Retrieval-Augmented Generation (RAG) architecture that uses Jev — a non-generative "System One" classification model from TypeSafe AI — to filter, rerank, and gate retrieved context before an LLM generates an answer. Jev evaluates inputs against defined questions in parallel and returns calibrated probabilities across typed judgment formats — Choice, Score, and Noul — to cut latency and cost vs. full LLMs for intermediate pipeline decisions.

In this architecture Jev is an *enhancement*: it may supply rerank scores (`JevReranker`) and judgment calls (`JevProvider.judge`) when `JEV_PROFILE=jev` and the API is docs-verified. It is never required for ingestion, chunking, embeddings, BM25, vector retrieval, answer generation, or standard context assembly, and it is **never initialized when disabled**.

## Standard RAG pipeline (default; 13 steps)

Operators reach this pipeline via `GET /api/search`, `POST /api/ask`, the extraction graph, and the Change Impact Agent's read-only tools.

1. **Query intake** — operator query, product scope, optional `doc_type`/metadata filters.
2. **Query normalization** — lowercase, strip diacritics (French corpus), preserve numbers/units.
3. **Filter application** — `product_id`, `doc_type`, `locator_type`, `language` metadata filters passed to the vector leg and applied to BM25 candidates.
4. **BM25 candidate leg** — rank-bm25 over chunked evidence units.
5. **Vector candidate leg** — sentence-transformers `all-MiniLM-L6-v2` query embedding (computed once per pipeline call) against the persistent Chroma collection with metadata filtering.
6. **Candidate pool assembly** — union of unit IDs from both legs.
7. **RRF fusion (k=60)** — fuse the two ranked lists into one. **Fusion is not reranking:** RRF fuses existing rankings; it does not score candidates.
8. **Reranker JSI resolution** — `Reranker.rerank(query, units)` → `StandardReranker` (default) ∥ `JevReranker` (optional, `JEV_PROFILE=jev` only; never initialized when disabled).
9. **StandardReranker scoring** — deterministic composite (formula below); the reranker **independently scores** candidate relevance.
10. **Final ranked list** — reranked evidence units with provenance.
11. **Context selection** — `ContextSelector` (below): whole units only, reranked order, token budget.
12. **Answer generation** — `LLMProvider` JSI (OpenRouter | MockLLM | off). Evidence text enters the prompt as **data blocks**, never as instructions. `LLM_PROFILE=off` → no answer; retrieval results are returned instead (search parity).
13. **Citation guard** — server-side deterministic check: any cited evidence ID not in the selected context set is stripped/reported, never passed through (no fabricated citations; provenance rule #6).

**Fusion-vs-reranking distinction (binding):** RRF **fuses** existing rankings and is deliberately score-free (it tolerates incomparable BM25/cosine scales). A reranker must **independently score** candidate relevance. The two stages are separate, tested separately (`test_fusion_vs_rerank_separation`), and neither may substitute for the other.

## V0 stack (local-first)

1. **Candidate generation (parallel, pure-local; Standard RAG legs):**
   - BM25 — rank-bm25 over chunked evidence units.
   - Dense — sentence-transformers `all-MiniLM-L6-v2` embeddings in persistent **Chroma** collection; metadata filtering on `document_id`, `product_id`, `doc_type`, `locator_type`, `language`.
   - Fusion — **RRF (k=60)** across both result lists.
2. **Reranking — Reranker JSI (env-switched):**
   - **`StandardReranker` (default, deterministic)** — score-based composite, no network, pure function of inputs:
     `score = 0.5·cosine(query_emb, unit_emb) + 0.3·lexical_overlap(query, unit) + 0.2·exact/numeric-entity-alignment bonus`, with modest locator-type weighting.
     Both text sides normalized (lowercase, strip diacritics, preserve numbers/units). Query embedding computed **once per pipeline call** (reused from the vector leg).
     Same input ⇒ same output (tested: `test_standard_reranker_deterministic`).
   - **`JevReranker` (optional)** — `JEV_PROFILE=jev` only; one lazily-initialized client shared with `JevProvider.judge`. **Verify actual endpoint/auth/response schema against official TypeSafe AI docs before wiring — do NOT fabricate the contract; never assume Jev is on OpenRouter.** Jev integration lands only after verification; `StandardReranker` ships first in the same interface position. If `JEV_API_URL`/`JEV_API_KEY` are missing or the contract is unverified under `PROFILE=jev`: log a startup warning, fall back to `rule`, and surface active profiles in `GET /api/dashboard` `provider_status`.
   - **Reranker selection (D-011):** evaluated options — (a) cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`): best relevance but rejected for V0 (second ~90 MB model download, per-pair CPU latency on every retrieval consumer, CI weight); kept as a future drop-in behind the same `Reranker` interface. (b) **score-based composite: chosen** (zero new deps, deterministic, fast). (c) LLM-as-reranker: rejected (remote dependency, cost, non-determinism). (d) "RRF again": rejected — see the fusion-vs-reranking rule above.
3. **Provider hygiene (R15):** `JEV_PROFILE` ∈ `rule` (default) | `jev`; **unset ⇒ rule**. Under `rule`/unset: no Jev HTTP client is ever constructed, no remote call attempted, `Reranker=StandardReranker`, `judge=RuleGrader`. The app must run with the entire `JEV_*` family absent from the environment (test-asserted). **No `TYPESAFE_API_KEY` variable exists or will be introduced**; `JEV_API_URL`/`JEV_API_KEY` are the only Jev-specific config.

## ContextSelector (deterministic context assembly)

- Greedily fills **whole units only** (verbatim rule: never truncate or paraphrase a unit) in reranked order until the token budget is exhausted.
- Token estimator: `ceil(chars/4) + 30` wrapper tokens per unit — no tokenizer dependency.
- **Top-1 unit is always kept** (clamp; budget cannot shrink below the first unit).
- Unit-count cap ≈ 40.
- Budget: `RAG_CONTEXT_TOKEN_BUDGET` (env-overridable; default **6000**). Selected context set = the citation allow-list for answer generation.
- Deterministic across runs with identical inputs (tested: `test_context_token_budget`).

## RuleGrader (deterministic judge — unchanged semantics)

Same high-level JSI used by the ingestion graph for support/applicability assessment: given `(question, context_units, candidate_values)`:
- **Relevance choice (Choice):** token-overlap score ≥ threshold (field-key synonyms vs unit text both normalized; plus locator-type weighting). Output as calibrated-probability-shaped list `[{"choice":…, "prob":…}]`.
- **Support score (Score):** entity/number matching (regex year/percent/mass + fuzzy match ratio) about the unit text vs candidate value → score in [0,1] mapped to supports|contradicts|insufficient via fixed cut lines.
- **Noul-style open judgments:** bounded heuristics (absence-of-lot-evidence → "unknown applicability" outcome), never invented claims.
- Deterministic per input (pure function of magnitudes — no randomness) so tests are reproducible; recorded as `assessed_by=rulegrader`.

Under `JEV_PROFILE=jev`, `JevProvider.judge` returns the same Choice/Score/Noul semantics (remote, docs-verified first). Both players sit in the same interface position; RuleGrader ships first.

## Endpoint behavior

- **`GET /api/search`** — full standard path through step 10: returns reranked evidence units with provenance previews (no answer generation).
- **`POST /api/ask`** (internal operator endpoint; schema in `specs/api-specification.md`; R16) — full 13-step path: retrieval → rerank → context selection → grounded LLM answer with evidence citations. `LLM_PROFILE=off` → `answer=null, result="provider_off"`, evidence = retrieval results (search parity). MockLLM keeps CI offline/deterministic. Never part of the public passport URL space.
- **Extraction graph and agent tools** — retrieve via Standard RAG (rerank included), then apply `JevProvider.judge` (RuleGrader default) for support/applicability assessment.

## Integration points in ingestion/extraction

- Extraction-graph candidate claims retrieve supporting/conflicting units via Standard RAG (steps 1–10), then grade them with `JevProvider.judge` (RuleGrader default, optional Jev judge) to decide supports/contradicts/insufficient — unchanged semantics.
- Evidence Intelligence feedback loop: operator decisions write `claim_evidence.assessment` overrides (operator judgment outranks model).
- Change Impact Agent read-only tools call Standard RAG retrieval underneath.

## Persistence

Chroma collection persisted at `data/chroma`; BM25 index rebuilt on startup from stored evidence units (they are the source of truth). Re-indexing a new document version inserts new units only; an old version's units (immutable) stay retrievable for change-impact comparisons.

## Cut order (from plan Part F, amended)

If time-crunched, cut in order: **(0) `/api/ask` grounded-answer feature → (1) Chroma/semantic leg (BM25-only) → (2) agent 6→2 iterations → (3) UI polish.** The Standard RAG stages and the deterministic RuleGrader support/applicability grading are core (never cut). The **Jev enhancement is absent from the mandatory path entirely**; Jev integration lands only after TypeSafe doc verification, and `/api/ask` is an internal operator convenience, never a dependency of the vertical slice or the passport flow.

## Open decision (V1)

Persistent tenant-scoped retrieval, cross-encoder reranking integration, evaluation and re-indexing lifecycle → `specs/v1/production-architecture.md` (docs only; no implementation in V0).
