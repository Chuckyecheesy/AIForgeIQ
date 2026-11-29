# Spec — RAG Pipeline — Standard RAG

**Decision (D-042, supersedes the optional enhancement mode of D-010):** the retrieval subsystem is **Standard RAG** — BM25 + vector hybrid retrieval, RRF fusion (k=60), the deterministic `StandardReranker`, and the deterministic `ContextSelector`. It is the **only** retrieval architecture: there is no model-enhanced mode, no Jev/TypeSafe client, no `JEV_*` or `TYPESAFE_API_KEY` variable, and support assessment is always the deterministic, network-free `RuleGrader`. The pipeline needs zero remote providers.

## Standard RAG pipeline (default; 13 steps)

Operators reach this pipeline via `GET /api/search`, `POST /api/ask`, and the Change Impact Agent's read-only tools. Ingestion does **not** call it: claim extraction is document-scoped and grades each candidate against the passage it cites (see §Integration points, D-049).

1. **Query intake** — operator query, product scope, optional `doc_type`/metadata filters.
2. **Query normalization** — lowercase, strip diacritics (French corpus), preserve numbers/units.
3. **Filter application** — `product_id`, `doc_type`, `locator_type`, `language` metadata filters passed to the vector leg and applied to BM25 candidates.
4. **BM25 candidate leg** — rank-bm25 over chunked evidence units.
5. **Vector candidate leg** — sentence-transformers `all-MiniLM-L6-v2` query embedding (computed once per pipeline call) against the persistent Chroma collection with metadata filtering.
6. **Candidate pool assembly** — union of unit IDs from both legs.
7. **RRF fusion (k=60)** — fuse the two ranked lists into one. **Fusion is not reranking:** RRF fuses existing rankings; it does not score candidates.
8. **Reranker resolution** — `StandardReranker.rerank(query, units)` (deterministic, zero-network; the only reranker).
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
   - **Reranker selection (D-011):** evaluated options — (a) cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`): best relevance but rejected for V0 (second ~90 MB model download, per-pair CPU latency on every retrieval consumer, CI weight); kept as a future drop-in behind the same `Reranker` interface. (b) **score-based composite: chosen** (zero new deps, deterministic, fast). (c) LLM-as-reranker: rejected (remote dependency, cost, non-determinism). (d) "RRF again": rejected — see the fusion-vs-reranking rule above.
3. **Provider hygiene (R15):** retrieval and judging construct no remote client at any stage — `Reranker=StandardReranker`, `judge=RuleGrader`. The app must run with no remote provider configured (test-asserted: `test_no_provider_client_when_disabled`).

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

The judge is always the RuleGrader; there is no remote judge.

## Endpoint behavior

- **`GET /api/search`** — full standard path through step 10: returns reranked evidence units with provenance previews (no answer generation).
- **`POST /api/ask`** (internal operator endpoint; schema in `specs/api-specification.md`; R16) — full 13-step path: retrieval → rerank → context selection → grounded LLM answer with evidence citations. `LLM_PROFILE=off` → `answer=null, result="provider_off"`, evidence = retrieval results (search parity). MockLLM keeps CI offline/deterministic. Never part of the public passport URL space.
- **Agent tools** — retrieve via Standard RAG (rerank included), then apply `RuleGrader` for support/applicability assessment.
- **Ingestion graph** — no retrieval. The extractor receives the evidence units of the version being ingested and `RuleGrader` grades every candidate against the passage named by its `evidence_unit_id` (see §Integration points).

## Integration points (ingestion, agent tools)

- **Extraction does not retrieve (D-049).** `ingestion.pipeline` hands `llm.extract_claims` the evidence units of the version being ingested, and `ingestion.linking.create_claims` grades each candidate with `RuleGrader` against the unit its `evidence_unit_id` names — an id that `providers.llm._candidates` drops unless it was one of the supplied units. A candidate's support must come from the passage that states it: a corpus-wide hit from another document could only lend it someone else's value, which is exactly the false product-level support the applicability rules exist to block. Retrieval here would also be premature — the version being ingested is indexed only after `ingest_status` leaves `linking`, so the citing passage would not yet be in the index it queried.
- **Cross-claim and cross-document comparison is deterministic code, not retrieval.** `ingestion.linking.detect_conflicts` flags competing values for one product + field, `reconciliation.assess_new_claim` classifies a new claim against the existing ones, and the change path (`change_detection` → agent report → deterministic flip) handles disagreement between documents (`specs/claim-lifecycle.md`, D-048).
- Evidence Intelligence feedback loop: operator decisions write `claim_evidence.assessment` overrides (operator judgment outranks model).
- Change Impact Agent read-only tools call Standard RAG retrieval underneath — it is the only consumer that reads the corpus around a claim.

## Persistence

Chroma collection persisted at `data/chroma`; BM25 index rebuilt on startup from stored evidence units (they are the source of truth). Re-indexing a new document version inserts new units only; an old version's units (immutable) stay retrievable for change-impact comparisons.

**The deployed package uses BM25 only** (`VECTOR_INDEX=off`, D-088). The Chroma persistence above is V0's local behaviour and the target that V1.3 replaces with a Postgres-backed index.

## V1.0 deployment deviation (D-088): BM25-only in the Lambda package

**Status:** temporary, in force until V1.3 stores vectors outside the local filesystem. The owner approved it on 2026-11-29 as the alternative to adding ECR.

**What changes.** `VECTOR_INDEX=off` builds a `NullVectorIndex` instead of the Chroma index (`backend/app/retrieval/indexing.py::build_vector_index`). It accepts ingestion writes and answers every query with no candidates, so step 5 above contributes an empty ranking and RRF fuses one list instead of two. `chromadb` is imported inside `VectorIndex.__init__`, so the deployed package never imports it and does not contain it. Steps 1–4, 6–13 are unchanged, `StandardReranker` is unchanged, and the RuleGrader is unchanged. `GET /api/search`, `POST /api/ask` and the agent's tools all keep their contracts; `/api/ask` still produces a grounded answer from the BM25 candidates.

**Why, with the numbers.** The measured dependency set is **610 MB** unzipped against Lambda's **250 MB** limit. Chroma contributes only 4.1 MB of its own code but drags in `onnxruntime` (80 MB), `kubernetes` (74 MB, never used), the Rust bindings (49 MB), `grpc` (40 MB) and `numpy` (24 MB) — ≈295 MB. Separate reason, same direction: a Lambda container's `/tmp` dies with the container, so a persistent Chroma directory there is a per-container index that silently disagrees with its neighbours. Dropping the leg for the first deployment is honest; shipping a per-container index would not be.

**What it costs.** Queries that share no tokens with the passage (paraphrase, synonym, translation) fall outside BM25's reach, so recall on those is lower than the hybrid V0 served locally. Ranking that does happen is still fused, reranked and citation-checked, and every unit keeps its provenance.

**Exit criteria.** V1.3 moves vectors into Postgres (pgvector) behind the same `VectorIndex` surface; `VECTOR_INDEX=chroma`-equivalent then returns as a Postgres-backed implementation with `off` retired. If the hybrid must return before V1.3, the alternative is a container image, which needs ECR and a fresh policy-10 approval.

**Evidence.** `tests/test_v10_bm25_only.py` — 2 tests: with `VECTOR_INDEX=off`, an ingested corpus answers `/api/search` for "recycled content" from the BM25 leg alone and `app.state.vector_index` is a `NullVectorIndex`; and the API's whole import graph plus `build_vector_index("off", …)` run in a subprocess where `chromadb` is refused by a meta-path finder, with `chromadb` absent from `sys.modules` and nothing created on disk.

## Cut order (from plan Part F, amended)

If time-crunched, cut in order: **(0) `/api/ask` grounded-answer feature → (1) Chroma/semantic leg (BM25-only) → (2) agent 6→2 iterations → (3) UI polish.** The Standard RAG stages and the deterministic RuleGrader support/applicability grading are core (never cut). `/api/ask` is an internal operator convenience, never a dependency of the vertical slice or the passport flow.

## Open decision (V1)

Persistent tenant-scoped retrieval, cross-encoder reranking integration, evaluation and re-indexing lifecycle → `specs/v1/production-architecture.md` (docs only; no implementation in V0).
