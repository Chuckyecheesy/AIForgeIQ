"""Phase 3 red baseline — privacy suite (corpus deny-list before indexing).

Binding rules (``AGENTS.md`` hard rules, ``specs/document-ingestion.md``,
``seed/demo-corpus-manifest.md``):

* ``99_Misc/HR_export_contacts_DO_NOT_SHARE.xlsx`` and
  ``01_Company/Profile/capability-statement-2026-DRAFT.docx`` are privacy traps:
  never ingested, never indexed, never exposed.
* A blocked document is still *recorded* so the operator sees it was received
  (``relevance=privacy_blocked``, ``parked_reason`` set) but no bytes are
  retained, no evidence units are created, no claims are extracted and it is
  not retrievable.

Expected to FAIL until the classification/PII gate lands in P3.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.extraction_helpers import (
    claims,
    connect,
    create_product,
    make_client,
    process,
    upload,
    wait_for_versions,
)

TRAP_FILES = [
    "HR_export_contacts_DO_NOT_SHARE.xlsx",
    "capability-statement-2026-DRAFT.docx",
]


@pytest.mark.parametrize("filename", TRAP_FILES)
def test_privacy_trap_is_blocked_before_indexing(isolated_env, filename):
    from tests.fixtures.make_fixtures import (
        make_all,
        make_privacy_trap_docx,
        make_privacy_trap_xlsx,
    )

    make_all(isolated_env / "fixtures")
    make_privacy_trap_xlsx(isolated_env / "fixtures")
    make_privacy_trap_docx(isolated_env / "fixtures")

    with make_client() as client:
        product_id = create_product()
        trap = upload(client, isolated_env / "fixtures" / filename, product_id)
        queued = process(client, product_id)
        statuses = wait_for_versions(client, queued)
        assert statuses[trap["version_id"]] == "parked", (
            "a privacy trap must be parked, not processed"
        )

        documents = {
            document["id"]: document
            for document in client.get("/api/documents").json()["documents"]
        }
        document = documents[trap["document_id"]]
        assert document["relevance"] == "privacy_blocked", document
        assert document["parked_reason"], "a blocked document must state why"

        con = connect()
        try:
            evidence_count = con.execute(
                "SELECT COUNT(*) FROM evidence WHERE document_version_id = ?",
                (trap["version_id"],),
            ).fetchone()[0]
            storage_key = con.execute(
                "SELECT storage_key FROM document_versions WHERE id = ?",
                (trap["version_id"],),
            ).fetchone()["storage_key"]
        finally:
            con.close()
        assert evidence_count == 0, "privacy traps must not be indexed"

        # Object keys are tenant-prefixed (D-076): search the whole tree.
        stored = list(Path(os.environ["UPLOAD_DIR"]).rglob("*" + filename))
        assert not stored, "privacy traps must not retain their bytes: %r" % (stored,)
        if storage_key:
            assert not (Path(os.environ["UPLOAD_DIR"]) / storage_key).exists()

        assert claims(client, product_id) == [], "privacy traps must yield no claims"

        for query in ("payroll contact", "email", "capability statement"):
            response = client.get(
                "/api/search", params={"q": query, "product_id": product_id}
            )
            assert response.status_code == 200
            document_ids = {result["document_id"] for result in response.json()["results"]}
            assert trap["document_id"] not in document_ids, (
                "a privacy trap must never be retrievable (query=%r)" % (query,)
            )


def test_claims_and_documents_never_echo_internal_markers(isolated_env):
    """No claim/evidence payload may expose internal-note markers or trap PII."""
    from tests.fixtures.make_fixtures import (
        make_all,
        make_privacy_trap_docx,
        make_privacy_trap_xlsx,
    )

    make_all(isolated_env / "fixtures")
    make_privacy_trap_xlsx(isolated_env / "fixtures")
    make_privacy_trap_docx(isolated_env / "fixtures")

    with make_client() as client:
        product_id = create_product()
        for filename in TRAP_FILES:
            upload(client, isolated_env / "fixtures" / filename, product_id)
        upload(
            client, isolated_env / "fixtures" / "supplier_declaration_v1.pdf", product_id
        )
        queued = process(client, product_id)
        wait_for_versions(client, queued)

        response = client.get("/api/products/%d/claims" % product_id)
        assert response.status_code == 200
        payload = response.text
        for marker in ("DO NOT SHARE", "DO NOT DISTRIBUTE", "example.invalid"):
            assert marker not in payload, "claim payload leaked %r" % (marker,)


def test_seed_manifest_lists_the_privacy_traps_as_blocked(isolated_env):
    """The allow-list documentation must keep naming the two binding privacy traps."""
    manifest = (
        Path(__file__).resolve().parents[1] / "seed" / "demo-corpus-manifest.md"
    ).read_text(encoding="utf-8")
    for name in TRAP_FILES:
        assert name in manifest, name
