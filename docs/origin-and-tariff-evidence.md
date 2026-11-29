# Origin & Tariff Evidence

**Status:** explanatory document (not a specification). Scope is governed by `specs/overview.md` (§V0 scope) and `specs/requirements.md` (§Out of scope). Verified corpus facts are cited from `docs/documentation-audit.md`; nothing here is a legal determination.

## 1. The question a broker actually asks

A tariff bill on a North American part is rarely caused by the part being foreign. It is caused by paperwork that cannot support the claim being made about it. The defensible chain is short and unforgiving:

1. **Where was the metal cast?** (melt/cast country — the upstream fact everything else rests on)
2. **Which lot?** A mill certificate is per lot, not per product line, and one lot can break the pattern.
3. **Who supplied it, and from which site?**
4. **Where was the part manufactured?**
5. **How is it classified?** (HTS/HS code — a separate determination from origin)
6. **Who certifies it, for which period, with which minimum data elements?**

Each link needs a document, and each document needs a version. The failure mode customers experience is not "we have no documents" — it is documents that disagree, evidence that has been paraphrased into a claim, and a marketing statement that outran its source.

## 2. What generic document search does not fix

| Failure mode | Why search doesn't help | Mechanism here |
| --- | --- | --- |
| A claim outlives its evidence | Retrieval returns passages, not a verdict on whether the claim is still supportable | Every claim points at an immutable `document_version` + page/sheet/row/cell locator + offsets + hash; a new version is a **change event**, not an overwrite |
| Typical values read as product values | "30% recycled" from a supplier datasheet looks identical to a lot value in a PDF | Every claim carries `evidence_scope`: `product_level` \| `supplier_lot` \| `supplier_typical` \| `unknown` |
| Unsupported claims get published anyway | Search cannot gate publication | Deterministic publish gate + human-only approval; the public projection is built from `verified` rows only |

## 3. What the platform actually does

- **Seven origin fields** in the 25-field set (`backend/app/review.py`, block `origin`): `country_of_manufacture`, `manufacturing_site`, `material_supplier`, `supplier_site`, `country_of_metal_cast`, `hs_code`, `manufacturing_process`. Origin is 1 of the 4 blocks the publish gate requires.
- **Scope tagging on every extracted claim**, derived from the source line (`backend/app/ingestion/extraction.py::_evidence_scope`): a line containing "lot" becomes `supplier_lot`; "typical"/"typique" becomes `supplier_typical`.
- **Verbatim provenance.** Evidence text is never normalized in place (French stays French, with an optional English normalization alongside); the claim cites the unit, not a paraphrase.
- **Conflicts and gaps are first-class.** Two documents disagreeing yields competing claims for one field; `[TBD]`/blank yields a **gap**, never a value.
- **Human verification only.** `ensure_human_actor` rejects any agent/model actor with 403 before the state change — origin claims cannot be approved by the LLM or the change-impact agent.
- **Gated, immutable publication.** Every block needs ≥1 verified claim; a published passport version is a snapshot, `public_id` is stable across versions.
- **Public projection is narrow.** Each published field exposes `value`, `unit`, `evidence_scope` plus explicit disclosures (`supplier-typical value`, `ISO 9001 — in progress`, and each pending field named as `<field>: under review`). Needs-review values are withheld.
- **Change impact, deterministic.** A new revision of an already-ingested document triggers a bounded, read-only investigation that cites evidence IDs from both versions; the agent recommends, a deterministic service flips the affected verified claim to `needs_review`, and it drops out of the next publication until a human re-approves. The same machinery covers the case this corpus is built around — **two different documents that disagree** (D-048): the overview's North American claim (2026-03-01) and mill cert CU-26-0611 (2026-05-24) are ordered by document date by deterministic code, the agent reports the contradiction, and the older verified value returns to review. A newer document proposes a value; it never verifies one, and when no ordering can be established the pair is an unresolved contradiction rather than a silent supersession.

## 4. Worked trace — AMB-230 (verified corpus facts)

| Origin field | Corpus evidence | What the platform yields |
| --- | --- | --- |
| `country_of_manufacture` | Spec sheet p.1, Stratford ON | Claim → human verify |
| `manufacturing_site` | Spec sheet p.1, 77 Millrace Industrial Road | Claim → human verify |
| `material_supplier` / `supplier_site` | Spec sheet p.1 / fiche, Alumarel inc., Saint-Hyacinthe QC | Claims → human verify |
| `country_of_metal_cast` | CU-25-0187: *pays de coulée* Canada (Québec). CU-26-0611: billet *Coulée aux Émirats arabes unis*. Origin tracker melt/cast column: empty | **Competing claims by lot + a gap** — cannot be collapsed into one product-level value |
| `hs_code` | Spec sheet p.1 prints "7616.99 (**suggested**)"; rests on informal notes | Claim flagged as weak evidence → verify or reject |
| `manufacturing_process` | Drawing / routings (TIG weld, machining) | Claim → human verify |

The headline case: `AMB_Series_Product_Overview.pdf` p.1–2 advertises a **"100% North American supply chain"** and "low-carbon Québec aluminium", while mill cert CU-26-0611 — the lot actually ordered in May 2026 (PO-26-0117) — records a billet cast in the UAE, and fiche rev2026-05 adds the rule that typical values do not apply to imported-billet lots. That is precisely the paperwork gap that turns into duty exposure — a broad origin statement, a lot-level document that contradicts it, and no traceable line between them. Here the contradiction is surfaced as an unresolved origin claim and a lot-scoped recycled-content conflict; the "100% North American" wording never reaches the passport, because it cannot be verified against the metal.

> Corpus caveat: the Avonbrook corpus is fictional sample data, including its tariff figures (e.g. the 50% threat in `Tariffs_2026/Meg_tariff_worries_Jan2027.eml` and the "certificate changes effective 22 August 2026" note). Treat those as scenario content, not current policy.

## 5. What it deliberately does not do

| Not done | Why |
| --- | --- |
| Rules-of-origin / tariff-shift / regional-value-content calculation | A legal determination with liability attached; findings differ by classification, de minimis treatment and agreement article |
| HTS/HS classification determination | `hs_code` is extracted evidence carrying a human verdict, not a classification opinion — the corpus's own value is marked "suggested" |
| Generating, signing or filing a CUSMA/USMCA certificate of origin | Certification is a signed declaration by an authorized person, not a generated artifact |
| Duty, landed-cost or retroactive-exposure calculation | Depends on entry data, programme and period outside this corpus |
| Broker/CBP/CBSA integration or submission | No external trade systems in V0 |

This boundary is explicit in `specs/overview.md` ("automated CUSMA/tariff/regulatory determinations" are out of scope) and `specs/requirements.md`. The product's job is to make the **evidence** defensible and the **claim** no broader than the evidence; the determination stays with the human and their broker. Mapping USMCA minimum data elements onto the field set and drafting a certificate packet for human signature is a V1 candidate — not built, not scheduled.

## 6. Where the transparency gap really was

Your read is fair, and it is a documentation failure, not a missing mechanism:

- The vision text is framed around buyer-facing DPP transparency and change impact. Origin appears as seven field names and one five-word out-of-scope line, so the tariff question is invisible even though the corpus is built around it.
- The demo beat sheet surfaces `country_of_metal_cast` only as a sub-bullet under "Gaps"; it is not staged as the origin/tariff beat it is.
- The public projection shows value + scope, not source references. The spec's **Source & Gap X-Ray** (document name/type/page refs, never passages) is specified but not implemented in the shipped API.
- `APW-CUSMA-2026-01_Certification_Brennick.pdf` and `Section232_Response_Brennick_Apr2026.xlsx` sit in the corpus but are not in the demo ingest list; `Origin_Tracker_DRAFT_Kelsey.xlsx` is listed for reuse. The seed allow-list is still a placeholder (`seed/demo-corpus-manifest.md`).
- ~~`README.md` references `scripts/demo.sh` and `docs/demo-runbook.md`; neither exists yet.~~ **Resolved 2026-11-28:** both exist; `scripts/demo.sh` is the one-command rehearsal (full and degraded modes).

Recommended, left for the spec owner to approve because specs are the source of truth and this document does not change them: stage the origin/tariff contradiction as its own beat in the demo beat sheet in `specs/overview.md`, instead of leaving it as a sub-bullet under gaps.

## 7. How to see it working today

With the backend on `:8000`:

1. `GET /api/products/{id}/claims?field_key=country_of_metal_cast` — competing lot claims and the gap, each with evidence IDs and source version.
2. `GET /api/claims/{id}` — evidence units with locator, offsets and verbatim text.
3. `GET /api/products/{id}` — completeness per block; the origin block shows verified/total, not a verdict.
4. Approve in the Review Center, then `POST /api/products/{id}/passport/publish` — blocked until every block has a verified claim.
5. `GET /api/passport/{public_id}` — verified origin values with `evidence_scope` and disclosures; nothing unverified.
