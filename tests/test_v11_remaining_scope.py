"""V1.1a — the last unscoped families (AT-017, third increment).

Calculations, reconciliation assessments, research runs and source claims, the
dashboard summary, and the document version history carried by ``GET
/api/documents``. Same setup as the other two V1.1a test modules: two seeded
tenants, a principal resolved for one of them, and the other tenant's ids asked
for directly. The demo path (no resolver) must still see everything, exactly as
V0 did.
"""

import hashlib
import json
import os
import sqlite3

from backend.app.tenancy import Principal
from tests.extraction_helpers import make_client


def _connect():
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _seed_tenant(name: str, part_number: str, token: str) -> dict:
    con = _connect()
    try:
        con.execute("INSERT INTO manufacturers (name) VALUES (?)", (name,))
        manufacturer_id = con.execute(
            "SELECT id FROM manufacturers WHERE name = ?", (name,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO products (manufacturer_id, part_number, name) VALUES (?, ?, ?)",
            (manufacturer_id, part_number, f"{name} bracket"),
        )
        product_id = con.execute(
            "SELECT id FROM products WHERE part_number = ?", (part_number,)
        ).fetchone()["id"]

        con.execute(
            "INSERT INTO documents (product_id, title, doc_type) VALUES (?, ?, 'spec_sheet')",
            (product_id, f"{name} spec sheet"),
        )
        document_id = con.execute(
            "SELECT id FROM documents WHERE product_id = ?", (product_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO document_versions "
            "(document_id, version_no, sha256, storage_key, ingest_status) "
            "VALUES (?, 1, ?, ?, 'complete')",
            (
                document_id,
                hashlib.sha256(name.encode()).hexdigest(),
                f"{document_id}_{name}.pdf",
            ),
        )
        version_id = con.execute(
            "SELECT id FROM document_versions WHERE document_id = ?", (document_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO evidence "
            "(document_version_id, locator_type, locator, char_start, char_end, text) "
            "VALUES (?, 'page', ?, 0, 40, ?)",
            (version_id, json.dumps({"page": 1}), f"{token} specification passage"),
        )
        evidence_id = con.execute(
            "SELECT id FROM evidence WHERE document_version_id = ?", (version_id,)
        ).fetchone()["id"]

        # An external research document, so a source claim can be created.
        con.execute(
            "INSERT INTO documents (product_id, title, doc_type, relevance) "
            "VALUES (?, ?, 'web_research', 'external')",
            (product_id, f"{name} regulation page"),
        )
        web_document_id = con.execute(
            "SELECT id FROM documents WHERE title = ?", (f"{name} regulation page",)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO document_versions "
            "(document_id, version_no, sha256, storage_key, ingest_status) "
            "VALUES (?, 1, ?, ?, 'complete')",
            (
                web_document_id,
                hashlib.sha256(f"{name}-web".encode()).hexdigest(),
                f"research/{web_document_id}.md",
            ),
        )
        web_version_id = con.execute(
            "SELECT id FROM document_versions WHERE document_id = ?", (web_document_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO evidence "
            "(document_version_id, locator_type, locator, char_start, char_end, text) "
            "VALUES (?, 'web', ?, 0, 40, ?)",
            (
                web_version_id,
                json.dumps({"url": f"https://example.test/{part_number}", "chunk": 0}),
                f"{token} regulation passage",
            ),
        )
        web_evidence_id = con.execute(
            "SELECT id FROM evidence WHERE document_version_id = ?", (web_version_id,)
        ).fetchone()["id"]

        con.execute(
            "INSERT INTO claims "
            "(product_id, field_key, value, evidence_scope, status, "
            "verification_status, source_document_version_id) "
            "VALUES (?, 'recycled_content', ?, 'product_level', 'verified', "
            "'verified', ?)",
            (product_id, json.dumps(35.0), version_id),
        )
        claim_id = con.execute(
            "SELECT id FROM claims WHERE product_id = ?", (product_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO calculations "
            "(product_id, formula_key, formula_version, output_value, status) "
            "VALUES (?, 'recycled_content_share', '1', ?, 'provisional')",
            (product_id, json.dumps(35.0)),
        )
        calculation_id = con.execute(
            "SELECT id FROM calculations WHERE product_id = ?", (product_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO reconciliation_assessments "
            "(product_id, field_key, new_claim_id, existing_claim_ids, classification) "
            "VALUES (?, 'recycled_content', ?, '[]', 'matches')",
            (product_id, claim_id),
        )
        assessment_id = con.execute(
            "SELECT id FROM reconciliation_assessments WHERE product_id = ?",
            (product_id,),
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO research_runs (product_id, query, profile, status) "
            "VALUES (?, ?, 'off', 'ok')",
            (product_id, f"{token} regulation query"),
        )
        research_run_id = con.execute(
            "SELECT id FROM research_runs WHERE product_id = ?", (product_id,)
        ).fetchone()["id"]
        con.commit()
        return {
            "manufacturer_id": int(manufacturer_id),
            "product_id": int(product_id),
            "document_id": int(document_id),
            "version_id": int(version_id),
            "evidence_id": int(evidence_id),
            "web_document_id": int(web_document_id),
            "web_evidence_id": int(web_evidence_id),
            "claim_id": int(claim_id),
            "calculation_id": int(calculation_id),
            "assessment_id": int(assessment_id),
            "research_run_id": int(research_run_id),
        }
    finally:
        con.close()


def _act_as(client, tenant_id: int, role: str = "manufacturer-admin"):
    client.app.state.principal_resolver = lambda request: Principal(
        tenant_id=tenant_id, role=role, name="tester", source="session"
    )
    return client


def _two_tenants(client) -> tuple[dict, dict]:
    return (
        _seed_tenant("Tenant One Ltd.", "T1-100", "zorblat"),
        _seed_tenant("Tenant Two GmbH", "T2-200", "zorblat"),
    )


def test_calculations_are_scoped_and_role_checked():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        listed = client.get("/api/calculations")
        assert listed.status_code == 200, listed.text
        ids = {item["id"] for item in listed.json()["calculations"]}
        assert ids == {second["calculation_id"]}

        assert (
            client.get(
                "/api/calculations", params={"product_id": first["product_id"]}
            ).status_code
            == 404
        )
        assert client.get(f"/api/calculations/{first['calculation_id']}").status_code == 404
        assert (
            client.post(
                f"/api/calculations/{first['calculation_id']}/approve"
            ).status_code
            == 404
        )

        own = f"/api/calculations/{second['calculation_id']}/approve"
        assert client.post(own).status_code == 200
        assert client.get(f"/api/calculations/{second['calculation_id']}").json()[
            "status"
        ] == "approved"

        _act_as(client, second["manufacturer_id"], role="read-only")
        assert client.post(own).status_code == 403


def test_reconciliation_assessments_are_scoped():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        listed = client.get("/api/reconciliation-assessments")
        assert listed.status_code == 200, listed.text
        ids = {item["id"] for item in listed.json()["reconciliation_assessments"]}
        assert ids == {second["assessment_id"]}

        assert (
            client.get(
                "/api/reconciliation-assessments",
                params={"product_id": first["product_id"]},
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/reconciliation-assessments/{first['assessment_id']}"
            ).status_code
            == 404
        )


def test_dashboard_summarises_only_the_callers_tenant():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        payload = client.get("/api/dashboard").json()
        assert {item["id"] for item in payload["products"]} == {second["product_id"]}
        assert payload["processing"]["documents"] == 2
        assert payload["processing"]["versions"] == 2

        client.app.state.principal_resolver = None
        everything = client.get("/api/dashboard").json()
        assert {item["id"] for item in everything["products"]} == {
            first["product_id"],
            second["product_id"],
        }


def test_research_runs_are_scoped_and_need_an_owned_product():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        listed = client.get("/api/research")
        assert listed.status_code == 200, listed.text
        ids = {item["id"] for item in listed.json()["runs"]}
        assert ids == {second["research_run_id"]}

        assert (
            client.get(
                "/api/research", params={"product_id": first["product_id"]}
            ).status_code
            == 404
        )
        assert (
            client.post(
                "/api/research",
                json={"query": "regulation", "product_id": first["product_id"]},
            ).status_code
            == 404
        )
        assert client.post("/api/research", json={"query": "regulation"}).status_code == 400


def test_research_source_claims_are_scoped_and_role_checked():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        body = {
            "field_key": "recycled_content",
            "value": 35,
            "product_id": second["product_id"],
        }
        foreign = client.post(
            f"/api/research/sources/{first['web_evidence_id']}/claims", json=body
        )
        assert foreign.status_code == 404, foreign.text

        own = client.post(
            f"/api/research/sources/{second['web_evidence_id']}/claims", json=body
        )
        assert own.status_code == 201, own.text
        assert own.json()["status"] == "needs_review"

        _act_as(client, second["manufacturer_id"], role="read-only")
        refused = client.post(
            f"/api/research/sources/{second['web_evidence_id']}/claims", json=body
        )
        assert refused.status_code == 403, refused.text


def test_document_version_history_is_scoped():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        documents = client.get("/api/documents").json()["documents"]
        document_ids = {item["id"] for item in documents}
        version_ids = {
            version["id"] for item in documents for version in item["versions"]
        }
        assert document_ids == {second["document_id"], second["web_document_id"]}
        assert first["document_id"] not in document_ids
        assert first["version_id"] not in version_ids
