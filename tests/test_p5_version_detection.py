"""Phase 5 red baseline — version detection on upload (AT-007).

Contract (``specs/document-ingestion.md`` §Upload & immutable versioning,
``specs/requirements.md`` R2, ``specs/api-specification.md``):

* A changed file whose logical identity (normalized title + doc_type +
  counterparty) matches an ingested document returns ``200
  {result:"needs_confirmation", matched_documents:[…]}`` — never a silent merge.
* The operator re-posts with ``same_logical_document_id`` and
  ``confirm_as_new_version=true`` → a new ``document_versions`` row
  (``version_no + 1``) plus a ``change_events`` row in ``pending_confirmation``.
* Confirmation is the only path to a version pairing (R2), identical bytes stay
  ``already_ingested`` (no second row), and the old version, its evidence and its
  claims are never mutated by the arrival of a revision.
"""

from __future__ import annotations

from tests.change_helpers import (
    change_event_rows,
    confirm_new_version,
    document_id_of,
    probe_upload,
    version_row,
    versions_for_document,
)
from tests.extraction_helpers import create_product, make_client, upload


def test_at007_v2_version_detection(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_supplier_declaration_v2_pdf

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)
    v2_path = make_supplier_declaration_v2_pdf(fixtures)

    with make_client() as client:
        product_id = create_product()
        v1 = upload(client, fixtures / "supplier_declaration_v1.pdf", product_id)

        probe = probe_upload(client, v2_path, product_id)
        assert probe.status_code == 200, probe.text
        body = probe.json()
        assert body.get("result") == "needs_confirmation", body
        matched = body.get("matched_documents") or []
        assert any(document_id_of(item) == v1["document_id"] for item in matched), (
            "the revised declaration must be offered against the document it revises; got %r"
            % (matched,)
        )
        confirmed = confirm_new_version(client, v2_path, product_id, v1["document_id"])
        assert confirmed["document_id"] == v1["document_id"], (
            "a confirmed revision stays one logical document"
        )
        assert confirmed["version_id"] != v1["version_id"]

        v2_row = version_row(confirmed["version_id"])
        assert int(v2_row["version_no"]) == 2
        assert int(version_row(v1["version_id"])["version_no"]) == 1
        assert v2_row["sha256"] != version_row(v1["version_id"])["sha256"]

        events = change_event_rows()
        assert len(events) == 1, events
        event = events[0]
        assert int(event["old_version_id"]) == v1["version_id"]
        assert int(event["new_version_id"]) == confirmed["version_id"]
        # The operator reads version numbers, not document_versions row ids.
        listed = client.get("/api/change-events", params={"product_id": product_id}).json()
        assert (listed["change_events"][0]["old_version_no"], listed["change_events"][0]["new_version_no"]) == (1, 2)
        assert event["status"] == "pending_confirmation", (
            "a confirmed pairing waits in pending_confirmation for investigation"
        )
        assert event["impact_report"] is None
        assert not event["affected_claim_ids"]


def test_changed_document_is_not_paired_without_human_confirmation(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_supplier_declaration_v2_pdf

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)
    v2_path = make_supplier_declaration_v2_pdf(fixtures)

    with make_client() as client:
        product_id = create_product()
        v1 = upload(client, fixtures / "supplier_declaration_v1.pdf", product_id)

        probe = probe_upload(client, v2_path, product_id)
        assert probe.status_code == 200, probe.text
        assert probe.json().get("result") == "needs_confirmation"

        versions = versions_for_document(v1["document_id"])
        assert [int(row["version_no"]) for row in versions] == [1], (
            "an unconfirmed upload must not create a version; got %r" % (versions,)
        )
        assert change_event_rows() == [], (
            "no change event may exist before the operator confirms the pairing"
        )


def test_confirmed_pairing_is_not_duplicated(isolated_env):
    from tests.fixtures.make_fixtures import make_all, make_supplier_declaration_v2_pdf

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)
    v2_path = make_supplier_declaration_v2_pdf(fixtures)

    with make_client() as client:
        product_id = create_product()
        v1 = upload(client, fixtures / "supplier_declaration_v1.pdf", product_id)
        confirm_new_version(client, v2_path, product_id, v1["document_id"])

        again = probe_upload(client, v2_path, product_id)
        assert again.status_code == 200, again.text
        assert again.json().get("result") == "already_ingested", again.text

        assert len(versions_for_document(v1["document_id"])) == 2
        assert len(change_event_rows()) == 1, "one pairing, one change event"


def test_at007_new_version_preserves_old_version_and_claims(isolated_env):
    from tests.change_helpers import build_version_change, evidence_ids_for_version

    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")

        v1_row = version_row(scenario["v1_version_id"])
        assert int(v1_row["version_no"]) == 1
        assert evidence_ids_for_version(scenario["v1_version_id"]), (
            "v1 evidence must survive the revision"
        )
        assert evidence_ids_for_version(scenario["v2_version_id"]), (
            "the revision must produce its own evidence units"
        )

        from tests.review_helpers import claim_row

        stored = claim_row(scenario["claim_id"])
        assert stored["status"] == "verified", (
            "a new version never mutates the prior claim; only the deterministic "
            "change-event service may move it"
        )
        assert int(stored["source_document_version_id"]) == scenario["v1_version_id"]
