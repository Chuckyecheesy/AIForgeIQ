"""Phase 3 red baseline — AT-001 … AT-005: extraction & evidence intelligence.

Expected to FAIL until the ingestion graph lands (TDD red baseline, see
``specs/testing-and-acceptance.md`` §3: P3 makes AT-001..AT-005 executable).

Contract under test (approved specs):

* ``POST /api/products/{id}/process`` runs, in the background worker,
  classify (doc_type / relevance / language) → extract candidate claims →
  Standard RAG retrieve → link evidence with a support assessment →
  validate (conflicts, gaps, applicability) for the product's queued
  versions (``specs/architecture.md`` ingestion_graph,
  ``specs/claim-lifecycle.md``).
* ``GET /api/products/{id}/claims`` lists candidate claims with
  ``field_key``, ``value``, ``unit``, ``evidence_scope``, ``status``,
  ``origin``, ``source_document_version_id`` and ``evidence_ids``
  (``specs/api-specification.md``).
* ``GET /api/claims/{id}/evidence`` returns the linked immutable evidence
  units (``evidence_id``, ``locator``, ``verbatim_text``, ``assessment``,
  ``assessed_by``, ``unit_hash``).
* Validation flags cross-claim conflicts in ``claim_conflicts`` and moves the
  competing claims to ``needs_review``; ingestion never produces a
  ``verified`` claim (approval is human-only — deterministic core rule).
* MockLLM (``LLM_PROFILE=mock``) is deterministic and offline, so the whole
  extraction pipeline is testable without remote providers. XLSX label/value
  pairs on one row (column A = label, column B = value) must yield claims
  whose evidence keeps sheet/row/col provenance.
"""

from __future__ import annotations

import json
import os
import re

from tests.extraction_helpers import (
    claims,
    connect,
    create_product,
    evidence_for,
    field_claims,
    is_gap,
    make_client,
    process,
    upload,
    value_text,
    wait_for_claims,
    wait_for_versions,
)


def test_at001_extract_spec_sheet_attributes(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        spec = upload(
            client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        mass_claims = field_claims(found, "net_mass_kg")
        assert mass_claims, "no net_mass_kg claim extracted from the spec sheet"
        assert any("1.42" in value_text(claim) for claim in mass_claims), (
            "spec sheet states 'Net mass: 1.42 kg'; got %r"
            % [value_text(claim) for claim in mass_claims]
        )
        assert any(((claim.get("unit") or "").lower() == "kg") for claim in mass_claims)

        revision_claims = field_claims(found, "drawing_revision")
        assert revision_claims, "no drawing_revision claim extracted"
        assert any("rev a" in value_text(claim).lower() for claim in revision_claims)

        filler_claims = field_claims(found, "filler_metal")
        assert filler_claims, "no filler_metal claim extracted"
        assert any("er4043" in value_text(claim).lower() for claim in filler_claims)

        assert all(
            (claim.get("unit") or "").lower() != "kg" or "1.42" in value_text(claim)
            for claim in mass_claims
        )
        for claim in found:
            assert claim.get("status") in {"extracted", "needs_review"}, claim
            assert claim.get("origin") == "llm", claim
            assert claim.get("source_document_version_id") == spec["version_id"]


def test_at002_v1_claims_have_evidence(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        declaration = upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        recycled = field_claims(found, "recycled_content")
        assert recycled, "no recycled_content claim extracted from declaration v1"
        v1_claims = [claim for claim in recycled if "35" in value_text(claim)]
        assert v1_claims, (
            "declaration v1 states 'Recycled aluminium content: 35 %%'; got %r"
            % [value_text(claim) for claim in recycled]
        )
        claim = v1_claims[0]
        assert claim.get("evidence_scope") == "supplier_typical", (
            "a supplier declaration value must be tagged supplier_typical, not %r"
            % (claim.get("evidence_scope"),)
        )
        assert claim.get("evidence_ids"), "claim carries no evidence links"
        assert claim.get("status") in {"extracted", "needs_review"}
        assert claim.get("source_document_version_id") == declaration["version_id"]

        units = evidence_for(client, claim["id"])
        assert units, "claim has no linked evidence units"
        assert any("35" in (unit.get("verbatim_text") or "") for unit in units)


def test_at003_provenance_chain(isolated_env):
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        declaration = upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        recycled = [
            claim
            for claim in field_claims(found, "recycled_content")
            if "35" in value_text(claim)
        ]
        assert recycled, "no 35 % recycled_content claim to trace"
        claim = recycled[0]

        units = evidence_for(client, claim["id"])
        assert units, "claim has no evidence units to trace"
        unit = units[0]
        assert {
            "evidence_id",
            "locator",
            "verbatim_text",
            "assessment",
            "assessed_by",
            "unit_hash",
        }.issubset(unit.keys()), unit
        assert unit.get("assessment") in {"supports", "contradicts", "insufficient"}
        assert unit.get("assessed_by") in {"rulegrader", "jev", "llm", "operator"}
        assert "recycl" in (unit.get("verbatim_text") or "").lower()

        con = connect()
        try:
            claim_row = con.execute(
                "SELECT source_document_version_id FROM claims WHERE id = ?",
                (claim["id"],),
            ).fetchone()
            assert claim_row is not None
            assert int(claim_row["source_document_version_id"]) == declaration["version_id"]

            for unit in units:
                evidence_row = con.execute(
                    "SELECT document_version_id, locator, text, unit_hash "
                    "FROM evidence WHERE id = ?",
                    (unit["evidence_id"],),
                ).fetchone()
                assert evidence_row is not None, unit
                assert int(evidence_row["document_version_id"]) == declaration["version_id"]
                assert evidence_row["unit_hash"] == unit["unit_hash"]
                assert "35" in (evidence_row["text"] or "")
                locator = evidence_row["locator"]
                if isinstance(locator, str):
                    locator = json.loads(locator)
                assert isinstance(locator, dict)
                assert int(locator.get("page") or 0) >= 1, locator

            version_row = con.execute(
                "SELECT document_id, version_no FROM document_versions WHERE id = ?",
                (declaration["version_id"],),
            ).fetchone()
            assert version_row is not None
            assert int(version_row["version_no"]) == 1
            document_row = con.execute(
                "SELECT product_id FROM documents WHERE id = ?",
                (version_row["document_id"],),
            ).fetchone()
            assert document_row is not None
            assert int(document_row["product_id"]) == product_id
        finally:
            con.close()


def test_at004_insufficient_evidence(isolated_env):
    """Unsupported content is reported as insufficient/gap — never invented as a value."""
    from tests.fixtures.make_fixtures import make_all, make_draft_dpp_xlsx

    make_all(isolated_env / "fixtures")
    make_draft_dpp_xlsx(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(
            client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        upload(client, isolated_env / "fixtures" / "draft_dpp_data.xlsx", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

        for claim in found:
            if is_gap(claim):
                continue
            units = evidence_for(client, claim["id"])
            assert units, "claim %r carries a value with no evidence unit" % (
                claim["field_key"],
            )
            verbatim = " ".join(str(unit.get("verbatim_text") or "") for unit in units)
            numbers = re.findall(r"\d+(?:\.\d+)?", value_text(claim))
            if numbers:
                assert any(number in verbatim for number in numbers), (
                    "claim %r value %r is not traceable to its evidence text %r"
                    % (claim["field_key"], value_text(claim), verbatim[:200])
                )

        gap_fields = {claim["field_key"] for claim in found if is_gap(claim)}
        assert {"carbon_footprint_per_part", "substances_of_concern"}.issubset(gap_fields), (
            "[TBD] draft rows must surface as gap signals; got gap fields %r" % (gap_fields,)
        )

        for claim in found:
            if not is_gap(claim):
                continue
            value = claim.get("value")
            if isinstance(value, dict):
                assert value.get("value") is None, "gap signal carries a claim value"
            else:
                assert value in (None, ""), "gap signal carries a claim value"

        assert not [
            claim
            for claim in found
            if claim["field_key"] in {"carbon_footprint_per_part", "substances_of_concern"}
            and not is_gap(claim)
        ], "a [TBD] slot must never become a value claim"

        assert not [
            claim
            for claim in found
            if claim["field_key"] == "end_of_life_recyclability" and not is_gap(claim)
        ], "no corpus evidence supports end_of_life_recyclability; nothing may be invented"


def test_at005_conflict_on_mass(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_draft_dpp_xlsx

    make_all(isolated_env / "fixtures")
    make_draft_dpp_xlsx(isolated_env / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(
            client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        upload(client, isolated_env / "fixtures" / "draft_dpp_data.xlsx", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = claims(client, product_id)

        mass_claims = field_claims(found, "net_mass_kg")
        assert mass_claims, "no net_mass_kg claims to compare"
        low = [claim for claim in mass_claims if "1.24" in value_text(claim)]
        high = [claim for claim in mass_claims if "1.42" in value_text(claim)]
        assert low, "the draft DPP's 1.24 kg mass claim was not extracted"
        assert high, "the spec sheet's 1.42 kg mass claim was not extracted"

        con = connect()
        try:
            rows = con.execute(
                "SELECT field_key, claim_ids, resolved_at FROM claim_conflicts"
            ).fetchall()
            conflicts = [row for row in rows if row["field_key"] == "net_mass_kg"]
            assert conflicts, "mass conflict (1.24 vs 1.42 kg) was not recorded"
            conflict = conflicts[0]
            claim_ids = conflict["claim_ids"]
            if isinstance(claim_ids, str):
                claim_ids = json.loads(claim_ids)
            recorded = {int(claim_id) for claim_id in claim_ids}
            assert {int(low[0]["id"]), int(high[0]["id"])} <= recorded, (
                "conflict must reference both competing claims; got %r" % (recorded,)
            )
            assert conflict["resolved_at"] is None, (
                "a fresh conflict is unresolved until a human resolves it"
            )
        finally:
            con.close()

        assert mass_claims, "no mass claims"
        for claim in low + high:
            assert claim.get("status") == "needs_review", (
                "competing values must move to needs_review, got %r"
                % (claim.get("status"),)
            )
        assert all(claim.get("status") != "verified" for claim in found), (
            "ingestion must never verify a claim (human approval only)"
        )
        assert os.environ["LLM_PROFILE"] == "mock"
