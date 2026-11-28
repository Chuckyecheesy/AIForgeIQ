# AIForgeIQ — Standard RAG Default Architecture Refactor (pre-implementation)

**Date:** 2026-11-28 · **Status:** implementation-ready
**Companion plan:** `.kilo/plans/1795833626060-aiforgeiq-v0-spec-and-build-plan.md` (amended in place by task T3 below)
**Deadline constraint:** hard cutoff Sun 2026-11-29 12:00 (per `specs/testing-and-acceptance.md`) — doc amendments run first; they are small and unblock correctly-shaped code.

---

## 1. Verified premise (read this first)

The repo contains **no implementation yet**. Verified facts:

- Commits: `9c86dd4` (Phase 0 docs), `6a578c9` (testing-and-acceptance spec). Nothing else.
- No `backend/`, `frontend/`, `seed/`, `tests/`, `scripts/`; **no** `pyproject.toml` / `package.json` / lockfiles anywhere.
- Existing artifacts to preserve: the spec corpus (`specs/*.md`), `AGENTS.md`, `docs/decisions-log.md` (D-001…D-009), `docs/documentation-audit.md`, the Phase 0 build plan.

**Consequence:** this "repository-wide RAG refactoring" is executed as a **spec-corpus + build-plan amendment** (the source of truth per AGENTS.md policy #2), followed by the already-planned Phase 1–7 build, which then implements Standard RAG as the default. Nothing about what the user calls "existing working functionality" is code — it is specs, and they are what gets surgically amended. Never silently diverge a spec: apply the amendments as explicit tasks and log decisions (D-010…D-012).

**Current Jev touchpoints to amend** (grep-verified):

| File | Current state |
| --- | --- |
| `specs/rag-pipeline.md` | Jev is a mandatory "gate" at the rerank position; "The gate itself (Jev/RuleGrader) must not be cut" |
| `specs/architecture.md` | Retrieval "(RAG-Jev)" component; `JevProvider.judge` JSI; degraded ladder starts with Jev |
| `specs/requirements.md` | R7 wording "Retrieval (RAG-Jev)… + RuleGrader"; R12 parity uses `JEV_PROFILE=rule` |
| `specs/api-specification.md` | `GET /api/search` = "RAG-Jev retrieval"; no answer-generation endpoint exists |
| `specs/autonomous-change-impact-agent.md` | `search_documents` tool "RAG-Jev retrieval underneath" |
| `specs/overview.md` | Scope line "RAG-Jev retrieval (BM25 + semantic + rule/Jev gating)"; degraded beat |
| `specs/frontend-specification.md` | Degraded-parity line only (no Jev UI exists — good) |
| `specs/testing-and-acceptance.md` | P2 scope naming; determinism policy mentions Jev; R12 test |
| `specs/v1/production-architecture.md` | V1.3 "RAG-Jev" row |
| `AGENTS.md` | Binding naming rule "retrieval subsystem is always written RAG-Jev"; env-var list; Jev docs-verification hard rule |
| `docs/decisions-log.md` | D-003 (RAG-Jev definition/naming, owner-confirmed), D-004 (fallback ladder) |
| `.kilo/plans/1795833626060-…build-plan.md` | Part B.3, Phase 2, Phase 3, Part D, Part F |

The BM25 (rank-bm25) + vector (MiniLM `all-MiniLM-L6-v2` in persistent Chroma) + RRF (k=60) candidate pool is already conventional and stays. The deltas: a standard reranker slot (currently occupied by the mandatory Jev gate), explicit token-budget context selection, Jev demoted to optional (never initialized when disabled), a grounded-answer endpoint, naming, and tests.

## 2. Confirmed decisions

1. **Grounded answer generation in scope (user-confirmed):** add a minimal `POST /api/ask` (question → hybrid retrieval → RRF → standard rerank → token-budget context → LLM answer with evidence citations) + a small Ask box in the Knowledge Workspace. Implemented **late** (after the P4 vertical slice), **cut-first** under time pressure. It is an internal operator endpoint — never part of the public passport URL space.
2. **Naming (user-confirmed):** the default subsystem is **Standard RAG** from now on; **"RAG-Jev"** names only the optional Jev-enhanced configuration (Jev rerank + Jev judge active). Amend the AGENTS.md naming rule and supersede D-003 accordingly. The model stays "Jev"; never write "Jev-RAG"/"JEV RAG"/"jev-rag" (the task brief's "Jev-RAG" phrasing is not adopted).
3. **Standard reranker (delegated — "choose the simplest effective"):** deterministic **score-based StandardReranker**, not a cross-encoder.
   - **Evaluated:** (a) cross-encoder (e.g. `cross-encoder/ms-marco-MiniLM-L-6-v2`): best relevance; rejects for V0 — second ~90 MB model download, per-pair CPU latency on every retrieval consumer, CI weight; kept as a future drop-in behind the same `Reranker` interface. (b) score-based composite: zero new deps, deterministic, fast — **chosen**. (c) LLM-as-reranker: rejected (remote dependency, cost, non-determinism). (d) "RRF again": rejected — RRF is **fusion** of existing rankings; a reranker must **independently score** candidate relevance. This distinction is stated verbatim in the amended spec and covered by separate tests.
   - StandardReranker score (pure function of inputs; no network): `0.5·cosine(query_emb, unit_emb) + 0.3·lexical_overlap(query, unit) + 0.2·exact/numeric-entity-alignment bonus`, modest locator-type weighting; both text sides normalized (lowercase, strip diacritics — French corpus — preserve numbers/units). Query embedding computed once per pipeline call (reuse from the vector leg).
4. **Fusion unchanged:** RRF, k=60 — evaluated and retained (matches existing spec; conventional, score-free so it tolerates incomparable BM25/cosine scales).
5. **Context selection:** deterministic `ContextSelector` — greedily fill **whole units only** (verbatim rule; never truncate or paraphrase a unit) in reranked order until the token budget is exhausted; estimator = `ceil(chars/4) + 30` wrapper tokens per unit (no tokenizer dependency); the top-1 unit is always kept (clamp); unit-count cap ~40. Default budget env-overridable via `RAG_CONTEXT_TOKEN_BUDGET` (default 6000).
6. **Jev provider hygiene:** `JEV_PROFILE` stays `rule`(default) | `jev`; **unset ⇒ rule**. Under `rule`: no Jev HTTP client is ever constructed, no remote call attempted, `Reranker=StandardReranker`, `judge=RuleGrader`. Under `jev`: one lazily-initialized client provides both `judge` (Choice/Score/Noul) and rerank scores; if `JEV_API_URL`/`JEV_API_KEY` are missing or the API contract is still unverified, log a startup warning, fall back to `rule`, and surface active profiles in `GET /api/dashboard` as a `provider_status` block. **No `TYPESAFE_API_KEY` variable exists or will be introduced** — the repo's `JEV_API_URL`/`JEV_API_KEY` are the only Jev-specific config, and the app must run with the entire `JEV_*` family absent from the environment (test-asserted).
7. **Preserved unchanged:** RuleGrader as the deterministic judge for evidence support assessment (`supports|contradicts|insufficient`) and applicability grading in the ingestion graph; evidence-unit provenance/immutability rules; OpenRouter `LLMProvider` JSI (openrouter|mock|off); TypeSafe docs-verification hard rule (no Jev endpoint fabricated; RuleGrader ships first in the same interface position); degraded-mode R12 path; all AT-001–016 numbering (ask-endpoint tests join the non-AT suites).

## 3. Target architecture (encoding target for the specs)

```
USER QUERY (operator: /api/ask · /api/search · extraction graph · change-agent tools)
  → QUERY PROCESSING (normalize; optionally product/doc_type metadata filters)
  → HYBRID RETRIEVAL: BM25 (rank-bm25) ∥ vector (MiniLM → persistent Chroma, metadata filters)
  → RESULT FUSION (RRF, k=60)                      ← fusion, not reranking
  → RERANKING: Reranker JSI → StandardReranker (DEFAULT) ∥ JevReranker (OPTIONAL, JEV_PROFILE=jev, lazy)
  → CONTEXT SELECTION: ContextSelector (token budget, whole units, deterministic)
  → LLM ANSWER GENERATION: LLMProvider (OpenRouter | MockLLM | off→search-parity)
  → SOURCE CITATIONS: evidence-ID-grounded; server validates cited IDs ⊆ context set
```

- Ingestion-time steps 1–5 (parse → chunk/evidence units → embed → vector index → BM25 index) are unchanged from `specs/document-ingestion.md` and Phase 2; retrieval is never in the ingestion path's critical dependency on Jev.
- Jev must never be: required for ingestion, chunking, embeddings, BM25, vector retrieval, answer generation, or standard context assembly — and must never be initialized when disabled (compliance matrix in §7).

**Module layout for the (future) backend — encode in specs, build in Phase 2/3:**

```
backend/app/retrieval/   indexing.py (BM25+Chroma legs) · fusion.py (RRF) · rerank.py (Reranker + StandardReranker)
                         context.py (ContextSelector) · pipeline.py (facade: search()/answer_context())
backend/app/providers/   llm.py (unchanged) · jev.py (JevProvider: judge + rerank-scores; lazy init; no-init-when-disabled)
backend/app/api/         routes/ask.py (POST /api/ask, late phase)
```

**`POST /api/ask` schema (add to `specs/api-specification.md`):**

```jsonc
// request  { "product_id":…, "question":"…", "doc_type":null, "top_k":20 }
// response { "answer":"…", "result":"ok|provider_off",
//            "evidence":[{ "evidence_id":…, "locator":{…}, "preview":"…", "document_id":…, "version_no":… }],
//            "provider":"mock|openrouter|off", "provider_status":{ "llm":"…", "jev":"rule|jev" } }
```

- Evidence text enters the prompt as **data blocks** (same prompt-injection defense as elsewhere: doc text never as instructions).
- `LLM_PROFILE=off` → `answer=null, result="provider_off"`, `evidence` = retrieval results (search parity). MockLLM profile keeps CI offline/deterministic.
- Server-side deterministic guard: any cited evidence ID not in the context set is stripped/reported, never passed through (no fabricated citations; provenance rule #6).

## 4. Task list (ordered; each is a discrete, verifiable change)

### T1 — Amend `specs/rag-pipeline.md` (largest edit; rewrite in place)

- Retitle: "RAG Pipeline — Standard RAG (default) with optional RAG-Jev enhancement".
- Replace the binding naming-rule header with: default subsystem = **Standard RAG**; **RAG-Jev** = the optional Jev-enhanced configuration; model = Jev; "Jev-RAG"/"JEV RAG" still forbidden. Reference D-010 (to be appended in T5).
- Keep the owner's RAG-Jev definition paragraph but mark it as describing the **optional enhancement mode**.
- Document the 13-step Standard RAG pipeline (§3 diagram) with the explicit fusion-vs-reranking distinction sentence.
- Candidate pool section: unchanged (rank-bm25 + MiniLM in persistent Chroma + RRF k=60) but relabeled Standard RAG legs.
- Add **Reranker JSI** section: `StandardReranker` (chosen; scoring formula from §2.3; determinism; rationale) + `JevReranker` (optional; `JEV_PROFILE=jev`; lazy init; TypeSafe docs-verification hard rule restated). Include the cross-encoder evaluation outcome (evaluated, deferred, drop-in interface preserved).
- Add **ContextSelector** section: token-budget policy from §2.5 (whole units, estimator, top-1 clamp, unit cap, `RAG_CONTEXT_TOKEN_BUDGET`).
- Integration-points section: extraction graph retrieves via Standard RAG then applies `JevProvider.judge` (RuleGrader default) for support/applicability — unchanged semantics, renamed pipeline; `GET /api/search` and agent `search_documents` run the full standard path (rerank included); `/api/ask` runs the full 13-step path.
- Replace the cut-order note "The gate itself must not be cut" with: Standard RAG stages and deterministic RuleGrader grading are core (never cut); the **Jev enhancement is absent from the mandatory path entirely**; Jev integration lands only after TypeSafe doc verification.
- Persistence section: unchanged (Chroma at `data/chroma`; BM25 rebuilt from evidence units on startup).

### T2 — Amend the remaining specs (surgical edits)

- `specs/architecture.md`: rename Retrieval component to "Standard RAG (…); optional RAG-Jev enhancement"; ingestion-graph line "retrieve via Standard RAG → link evidence + support assessment (RuleGrader default, optional Jev judge)"; add `Reranker` to the provider-JSI list; degraded ladder becomes: (1) `LLM=openrouter` + optional `JEV=jev` (enhanced mode); (2) `JEV=rule` default — Standard RAG fully active; (3) `LLM=off` → manual entry, retrieval/search/ask-parity still live; (4) define **the app runs with the entire `JEV_*` env family unset**. Risks paragraph: replace "Jev unverifiable → RuleGrader (interface-identical)" with "Jev unverifiable → never wired; Standard RAG unaffected".
- `specs/requirements.md`: reword R7 to "Retrieval (Standard RAG) works with **zero remote providers** and with the `JEV_*` environment entirely unset". Add **R15**: Jev optional; not required for ingestion/chunking/embeddings/BM25/vector/answer-generation/context assembly; not initialized when disabled; no `TYPESAFE_API_KEY` variable. Add **R16**: minimal grounded-answer endpoint (`/api/ask`) per api-spec, internal-only, search-parity when `LLM_PROFILE=off`. Adjust R12 wording to "…with `LLM_PROFILE=off` and `JEV_PROFILE=rule` **or JEV unset**". Leave AT table numbering untouched; append the new non-AT suites to the trailing list.
- `specs/api-specification.md`: `GET /api/search` → "Standard RAG retrieval (hybrid BM25+vector, RRF fusion, standard rerank) → reranked evidence units with provenance previews". Add `POST /api/ask` row + schema (§3). Add `provider_status` block to `GET /api/dashboard`. Public/private split table: `/api/ask` explicitly internal.
- `specs/autonomous-change-impact-agent.md`: tool note → "Standard RAG retrieval underneath (BM25+vector+RRF+standard rerank)".
- `specs/overview.md`: scope line → "Standard RAG retrieval (BM25 + semantic + RRF + standard reranking) with optional RAG-Jev enhancement"; degraded beat wording gains "JEV env unset" rehearsal variant.
- `specs/frontend-specification.md`: add Ask box to Knowledge Workspace (answer + citation chips linking to evidence units; provider-off state renders retrieval-only "search parity" view); note `provider_status` surfaced in the processing strip area; keep degraded-parity line (adjust per R12 wording).
- `specs/testing-and-acceptance.md`: P2 scope wording gains "standard reranker + ContextSelector"; correctness-definition additions (§5 below); rehearsal matrix gains a JEV-unset run; cut order: new first cut = `/api/ask` feature (before Chroma→BM25-only), since the vertical slice and passport flow never depend on it.
- `specs/v1/production-architecture.md`: V1.3 row/naming → "Standard RAG persistent retrieval (tenant-scoped); optional Jev enhancement"; keep V1 JSI-migration note (`JevProvider` boundary remains migration-friendly).

### T3 — Amend `.kilo/plans/1795833626060-aiforgeiq-v0-spec-and-build-plan.md`

- Part B.3: append an amendment note — candidate pool renamed Standard RAG; Jev demoted to optional enhancement (see new decisions-log D-010); keep the original owner-confirmed definition text as historical record.
- Phase 2: retrieval bullet gains "standard reranker + ContextSelector (token budget); zero-Jev operation".
- Phase 3: "RAG-Jev retrieve … Jev gate" → "Standard RAG retrieve (hybrid+RRF+rerank) → support assessment via `JevProvider.judge` (RuleGrader default, optional Jev)".
- Part D: provider JSI list gains `Reranker` (Standard|Jev) and ContextSelector vocabulary note; degraded ladder rebased per T2; R12 phrasing per R12 amendment.
- Part F: risk 1 → "Jev API unverifiable → never wired; Standard RAG fully covers V0"; cut order gains "/api/ask feature first".
- Add `/api/ask` + Ask-box as a late optional item (alongside P6), referencing R16.

### T4 — Amend `AGENTS.md`

- Naming rules section: substitute the single "always RAG-Jev" rule with the user-confirmed triad (Standard RAG / RAG-Jev = optional Jev-enhanced configuration / Jev = the model). Add a pointer to D-010.
- Environment & commands: `JEV_API_URL`, `JEV_API_KEY`, `JEV_PROFILE` marked **optional — Jev enhancement only; unset means Standard RAG only**; add `RAG_CONTEXT_TOKEN_BUDGET` (optional, default 6000); state explicitly no `TYPESAFE_API_KEY` variable is used.
- The "Jev API must be verified against official TypeSafe AI docs before wiring" hard rule stays **verbatim**; add "Jev must not be initialized when `JEV_PROFILE != jev`".

### T5 — Append `docs/decisions-log.md` entries

- **D-010 — Standard RAG is the default retrieval architecture.** Decision (user-directed refactor, user-confirmed 2026-11-28): Standard RAG (BM25+vector hybrid, RRF k=60, StandardReranker, token-budget ContextSelector, optional `/api/ask` grounded answers) is the primary system; Jev becomes an optional relevance-scoring/context-selection enhancement behind `JevProvider`/`Reranker` JSIs, never initialized when disabled; the app runs completely without Jev, the TypeSafe SDK, and any `TYPESAFE_*` key. Naming: default subsystem "Standard RAG"; "RAG-Jev" = the enhanced configuration only. **Supersedes in part D-003** (definition/naming rule retained for the *enhancement mode*; the "gate must not be cut" framing is superseded) and amends D-004's ladder order. Rationale: robustness/degraded-mode parity (R7/R12/R15), zero mandatory external AI dependency for retrieval, hackathon deadline safety. Date 2026-11-28.
- **D-011 — StandardReranker = deterministic score-based composite.** Record the cross-encoder / score-based / LLM-as-reranker evaluation (`§2.3` above), the formula, and the cross-encoder drop-in path. Date 2026-11-28.
- **D-012 — Minimal grounded-answer endpoint `/api/ask`.** In scope, late-phase, cut-first; internal-only; search parity when `LLM_PROFILE=off`; citation-ID guard deterministic. Date 2026-11-28.

### T6 — Amendment checkpoint (CP-A) + build-out

- CP-A acceptance (before any code): `rg -n "RAG-Jev|Jev" specs/ AGENTS.md docs/ .kilo/plans/` shows residual mentions **only** as optional-enhancement references (amended sections, D-003 historical text, D-010…D-012); no doc still asserts a mandatory Jev gate; all amended files committed (repo protocol: checkpoint commits are pre-authorized per AGENTS.md working protocol).
- Then the standard phase build (P1→P7 per the amended plan) proceeds unchanged in substance; P2 now delivers retrieval with reranker + ContextSelector and a zero-Jev-environment proof; `/api/ask` lands late (P6 adjacency); rehearsal adds a `JEV_*`-unset run.

## 5. Validation plan (additions to `specs/testing-and-acceptance.md` correctness definition)

New non-AT suites (fixtures stay synthetic + deterministically generated; CI never touches the network):

1. `test_standard_reranker_deterministic` — same input ⇒ same output; pure-function property.
2. `test_fusion_vs_rerank_separation` — construct a case where RRF order and StandardReranker order differ (lexical-miss/semantic-hit); assert reranker is an independent scorer (guards the "fusion ≠ reranking" rule).
3. `test_no_jev_init_when_disabled` — run ingestion-retrieval-ask path with `JEV_PROFILE=rule` and with the entire `JEV_*` env unset, monkeypatching any HTTP-client constructor to raise; nothing in the pipeline constructs a Jev client (R15).
4. `test_context_token_budget` — whole-unit fills, rerank order respected, budget respected, top-1 always present, deterministic across runs.
5. `test_ask_grounded_citations` (MockLLM) — every cited evidence ID exists, belongs to the product scope, and is within the selected context set; fabricated-ID citations are stripped by the server guard.
6. `test_ask_provider_off` — `/api/ask` with `LLM_PROFILE=off` returns search-parity payload (`answer:null, result:"provider_off"`).
7. R12 parity test strengthened: `LLM_PROFILE=off` with the `JEV_*` family **unset** (manual entry → approve → publish still green).

Commands of record (unchanged): `cd backend && uv run pytest && uv run ruff check .`; `cd frontend && npm run lint && npm run build`; `scripts/demo.sh` ×2 in rehearsal, once with `LLM_PROFILE=openrouter` (+ optional `JEV_PROFILE=jev` if — and only if — TypeSafe docs were verified) and once with all providers off and `JEV_*` unset.

## 6. Requirement-compliance matrix (user §2.2 → enforcement → test)

| "Jev must not be required for…" | Enforcement | Test |
| --- | --- | --- |
| ingestion / chunking / embeddings / BM25 / vector retrieval | Standard RAG modules have no `jev` import path; JevProvider opt-in only | #3 (+ P2 zero-provider checkpoint) |
| answer generation | `/api/ask` uses LLMProvider only | #6 |
| standard context assembly | ContextSelector is deterministic-local | #4 |
| not initialized when disabled | lazy-init + factory guard; `rule`/unset ⇒ no client | #3 |
| no Jev authentication dependency for standard RAG | `JEV_*` unset ⇒ everything runs | #3, #7 |
| no TypeSafe SDK / no `TYPESAFE_API_KEY` | text rule in `rag-pipeline.md` + AGENTS.md env section; no such dep/var introduced | review + #3 |

## 7. Risks & cut order

1. **Deadline pressure (Nov 29 12:00):** spec amendments are the critical path but small; do T1–T5 immediately and commit before starting P1. If any build phase overruns, cut in order: **(0) `/api/ask` + Ask box → (1) Chroma semantic leg (BM25-only) → (2) agent 6→2 iterations → (3) UI polish.** Never cut: approval gate, allow-list projection, provenance, versioning, QR.
2. **Jev API still unverified:** irrelevant to the default path by design; JevReranker/judge wiring stays gated on TypeSafe doc verification (AGENTS.md hard rule; RuleGrader position unchanged). Misconfiguration (`PROFILE=jev` without keys/verification) ⇒ warn + fall back + surface in `provider_status`.
3. **Amendment misses a doc spot:** CP-A grep sweep + review of every file in §1's table.
4. **Cross-encoder temptation mid-build:** deferred by D-011; only revisit post-deadline (V1 window) behind the existing `Reranker` interface.
5. **Chroma/vector leg runtime failures:** unchanged — BM25-only remains a supported degraded configuration.

## 8. Out of scope / preserved

- No V1/AWS work (brief policy #3); `specs/v1/` remains documentation-only.
- RuleGrader grading semantics, evidence-unit provenance/immutability, claim lifecycle, publish gate, agent boundaries, privacy traps: untouched.
- AT-001–016 numbering and synthetic 35%→20% fixture story: untouched.
- Cross-encoder integration, tenant-scoped retrieval evaluation, chat/multi-turn UI: deferred (documented in D-011 / V1 doc).
