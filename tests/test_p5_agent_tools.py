"""Phase 5 red baseline — the read-only Change Impact Agent toolset.

Contract (``specs/autonomous-change-impact-agent.md`` §Tools, AT-016 at P5):

* Exactly six tools exist — ``search_documents``, ``get_document_versions``,
  ``search_claims``, ``retrieve_evidence``, ``compare_claims`` and
  ``generate_impact_report`` — and the class exposes no approve/publish/verify/
  reject/edit/apply path. The deterministic flip lives outside the agent package.
* Five tools are read-only: claims, statuses, history, evidence,
  ``document_versions`` and ``passport_versions`` are unchanged by any of them.
  ``generate_impact_report`` writes only ``change_events.impact_report``.
* ``search_documents`` sits on Standard RAG (BM25+vector+RRF+standard rerank), so
  it works with no remote provider configured.
* ``search_claims`` returns claims plus their dependency/evidence ids and never
  leaks evidence passages; ``retrieve_evidence`` is the only tool that returns
  verbatim text (with provenance).
"""

from __future__ import annotations

from tests.change_helpers import (
    TOOL_NAMES,
    build_version_change,
    change_event_row,
    evidence_ids_for_version,
    evidence_row,
    open_tools,
    rows,
    sample_report,
)
from tests.extraction_helpers import make_client
from tests.review_helpers import manual_claim


def _state() -> dict:
    return {
        "claims": {int(row["id"]): row["status"] for row in rows("SELECT id, status FROM claims")},
        "versions": rows("SELECT id, sha256, document_id FROM document_versions ORDER BY id"),
        "evidence": rows("SELECT id, unit_hash FROM evidence ORDER BY id"),
        "history": rows("SELECT id, claim_id, to_status FROM claim_status_history ORDER BY id"),
        "passports": rows("SELECT id, public_id, version_no FROM passport_versions ORDER BY id"),
    }


def test_agent_toolset_is_exactly_the_six_read_only_tools(isolated_env):
    from backend.app.agent import tools as agent_tools

    assert set(agent_tools.TOOL_NAMES) == set(TOOL_NAMES)

    public = {name for name in dir(agent_tools.ChangeImpactTools) if not name.startswith("_")}
    for capability in ("approve", "publish", "verify", "reject", "edit", "apply", "flip"):
        offenders = sorted(name for name in public if capability in name)
        assert not offenders, (
            "the agent toolset must not expose a %r capability: %r" % (capability, offenders)
        )

    import backend.app.agent as agent_package

    assert not hasattr(agent_package, "apply_impact_report"), (
        "applying the report is a deterministic service, never an agent capability"
    )
    from backend.app import change_impact

    assert callable(change_impact.apply_impact_report)


def test_agent_tools_never_mutate_claims_or_passports(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        before = _state()

        tools, session = open_tools(client)
        try:
            tools.search_documents("recycled aluminium content")
            versions = tools.get_document_versions(scenario["document_id"])
            assert versions, "the revised document must list both versions"

            found = tools.search_claims(
                product_id=scenario["product_id"], field_key="recycled_content"
            )
            assert found, "search_claims returned no recycled_content claims"
            evidence_ids = [int(eid) for claim in found for eid in claim["evidence_ids"]]
            assert evidence_ids

            tools.retrieve_evidence(evidence_ids)
            tools.compare_claims(scenario["claim_id"], scenario["v2_claim_id"])
            tools.generate_impact_report(sample_report(scenario))
        finally:
            session.close()

        after = _state()
        for key in ("claims", "versions", "evidence", "history", "passports"):
            assert after[key] == before[key], (
                "a read-only agent tool changed %s: %r -> %r"
                % (key, before[key], after[key])
            )

        assert change_event_row(scenario["change_event_id"])["impact_report"] is not None, (
            "generate_impact_report must persist the report"
        )


def test_search_documents_returns_rag_units_with_provenance(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        tools, session = open_tools(client)
        try:
            results = tools.search_documents("recycled aluminium content")
        finally:
            session.close()

        assert results, "Standard RAG retrieval returned nothing for the corpus text"
        for unit in results:
            assert {"document_id", "document_version_id", "evidence_id"} <= set(unit), unit
            assert unit["evidence_id"]

        versions = {int(unit["document_version_id"]) for unit in results}
        assert scenario["v2_version_id"] in versions, (
            "the revised declaration's passage must be retrievable: %r" % (versions,)
        )
        assert any(
            "recycl" in str(unit.get("preview") or unit.get("text") or "").lower()
            for unit in results
        )


def test_get_document_versions_lists_old_and_new_with_refs(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        tools, session = open_tools(client)
        try:
            versions = tools.get_document_versions(scenario["document_id"])
        finally:
            session.close()

        by_version = {int(item["version_no"]): item for item in versions}
        assert set(by_version) == {1, 2}, by_version
        for item in versions:
            assert {"version_id", "version_no", "sha256", "storage_key"} <= set(item), item
            assert item["storage_key"], "a version must carry its storage ref"
        assert int(by_version[1]["version_id"]) == scenario["v1_version_id"]
        assert int(by_version[2]["version_id"]) == scenario["v2_version_id"]
        assert by_version[1]["sha256"] != by_version[2]["sha256"]


def test_search_claims_filters_and_carries_no_evidence_text(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        tools, session = open_tools(client)
        try:
            found = tools.search_claims(
                product_id=scenario["product_id"], field_key="recycled_content"
            )
            verified = tools.search_claims(
                product_id=scenario["product_id"],
                field_key="recycled_content",
                status="verified",
            )
        finally:
            session.close()

        ids = {int(claim["id"]) for claim in found}
        assert {scenario["claim_id"], scenario["v2_claim_id"]} <= ids, ids
        assert [int(claim["id"]) for claim in verified] == [scenario["claim_id"]]

        for claim in found:
            assert {
                "id",
                "field_key",
                "value",
                "status",
                "evidence_scope",
                "source_document_version_id",
                "evidence_ids",
                "dependencies",
            } <= set(claim), claim
            assert isinstance(claim["dependencies"], list), claim
            assert claim["evidence_ids"], "a claim must carry its evidence ids"
            assert "verbatim_text" not in claim, "passages belong to retrieve_evidence only"
            assert "text" not in claim, "passages belong to retrieve_evidence only"


def test_retrieve_evidence_returns_verbatim_text_and_locator(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        wanted = evidence_ids_for_version(scenario["v2_version_id"])[:1]
        assert wanted, "the revised version must have evidence units"

        tools, session = open_tools(client)
        try:
            units = tools.retrieve_evidence(wanted)
        finally:
            session.close()

        assert len(units) == len(wanted)
        unit = units[0]
        stored = evidence_row(wanted[0])
        assert int(unit["evidence_id"]) == wanted[0]
        assert unit["verbatim_text"] == stored["text"], (
            "evidence text is returned verbatim, never paraphrased"
        )
        assert int(unit["document_version_id"]) == scenario["v2_version_id"]
        assert unit["locator"] == stored["locator"]
        assert isinstance(unit["locator"], dict) and unit["locator"], unit["locator"]


def test_compare_claims_detects_value_and_scope_changes(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        product_level = manual_claim(
            client, scenario["product_id"], "recycled_content", "35", scope="product_level"
        )
        same_value = manual_claim(
            client, scenario["product_id"], "recycled_content", "35", scope="supplier_typical"
        )

        tools, session = open_tools(client)
        try:
            changed = tools.compare_claims(scenario["claim_id"], scenario["v2_claim_id"])
            unchanged = tools.compare_claims(scenario["claim_id"], same_value["id"])
            scope_only = tools.compare_claims(scenario["claim_id"], product_level["id"])
        finally:
            session.close()

        assert changed["field_key"] == "recycled_content"
        assert changed["verdict"] == "changed", changed
        assert changed["value_changed"] is True
        assert {"value_a", "value_b", "scope_a", "scope_b"} <= set(changed), changed

        assert unchanged["verdict"] == "unchanged", unchanged
        assert unchanged["value_changed"] is False

        assert scope_only["value_changed"] is False
        assert scope_only["scope_changed"] is True, (
            "35 % supplier-typical vs 35 % product-level is an applicability change"
        )
        assert scope_only["verdict"] == "changed", scope_only
