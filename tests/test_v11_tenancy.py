"""V1.1a — tenant isolation and server-side roles (AT-017, first slice).

Two seeded tenants, one principal resolved per request from application state.
What this proves: another tenant's product, claim, claim evidence, documents and
evidence are unreachable by id, lists are scoped, an upload must name a product
the caller owns, and the role checks are server-side. What it does not prove yet
(the remaining families and the real identity provider) is listed in D-060.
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


def _seed_tenant(name: str, part_number: str, field_key: str, value: float) -> dict:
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
            "INSERT INTO documents (product_id, title) VALUES (?, ?)",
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
            "VALUES (?, 'page', ?, 0, 12, ?)",
            (version_id, json.dumps({"page": 1}), f"{name} passage"),
        )
        evidence_id = con.execute(
            "SELECT id FROM evidence WHERE document_version_id = ?", (version_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO claims "
            "(product_id, field_key, value, evidence_scope, status, verification_status) "
            "VALUES (?, ?, ?, 'product_level', 'needs_review', 'needs_review')",
            (product_id, field_key, json.dumps(value)),
        )
        claim_id = con.execute(
            "SELECT id FROM claims WHERE product_id = ?", (product_id,)
        ).fetchone()["id"]
        con.execute(
            "INSERT INTO claim_evidence (claim_id, evidence_id, assessment) "
            "VALUES (?, ?, 'supports')",
            (claim_id, evidence_id),
        )
        con.commit()
        return {
            "manufacturer_id": int(manufacturer_id),
            "product_id": int(product_id),
            "document_id": int(document_id),
            "version_id": int(version_id),
            "evidence_id": int(evidence_id),
            "claim_id": int(claim_id),
        }
    finally:
        con.close()


def _claim_status(claim_id: int) -> str:
    con = _connect()
    try:
        return con.execute(
            "SELECT status FROM claims WHERE id = ?", (claim_id,)
        ).fetchone()["status"]
    finally:
        con.close()


def _act_as(client, tenant_id: int | None, role: str = "manufacturer-admin"):
    client.app.state.principal_resolver = lambda request: Principal(
        tenant_id=tenant_id, role=role, name="tester", source="session"
    )
    return client


def _two_tenants(client) -> tuple[dict, dict]:
    first = _seed_tenant("Tenant One Ltd.", "T1-100", "net_mass_kg", 2.1)
    second = _seed_tenant("Tenant Two GmbH", "T2-200", "recycled_content", 35.0)
    return first, second


def test_a_second_tenant_cannot_read_another_tenants_product():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        assert client.get(f"/api/products/{first['product_id']}/claims").status_code == 404
        assert client.get(f"/api/products/{first['product_id']}").status_code == 404
        assert client.get(f"/api/products/{first['product_id']}/passport").status_code == 404

        own = client.get(f"/api/products/{second['product_id']}/claims")
        assert own.status_code == 200, own.text
        assert [item["id"] for item in own.json()["claims"]] == [second["claim_id"]]


def test_a_second_tenant_cannot_decide_another_tenants_claim():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        response = client.post(f"/api/claims/{first['claim_id']}/approve")
        assert response.status_code == 404, response.text
        assert _claim_status(first["claim_id"]) == "needs_review"

        own = client.post(f"/api/claims/{second['claim_id']}/approve")
        assert own.status_code == 200, own.text
        assert _claim_status(second["claim_id"]) == "verified"


def test_a_second_tenant_cannot_read_another_tenants_claim_evidence():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        assert client.get(f"/api/claims/{first['claim_id']}/evidence").status_code == 404
        own = client.get(f"/api/claims/{second['claim_id']}/evidence")
        assert own.status_code == 200, own.text
        assert own.json()["evidence"], own.text


def test_documents_and_the_evidence_picker_are_scoped():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        documents = client.get("/api/documents").json()["documents"]
        assert [item["id"] for item in documents] == [second["document_id"]]

        evidence = client.get("/api/evidence").json()["evidence_units"]
        assert [item["evidence_id"] for item in evidence] == [second["evidence_id"]]

        assert (
            client.get(
                "/api/evidence", params={"product_id": first["product_id"]}
            ).status_code
            == 404
        )


def test_a_read_only_role_can_read_but_cannot_decide():
    with make_client() as client:
        _, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"], role="read-only")

        assert client.get(f"/api/products/{second['product_id']}/claims").status_code == 200
        refused = client.post(f"/api/claims/{second['claim_id']}/approve")
        assert refused.status_code == 403, refused.text
        assert _claim_status(second["claim_id"]) == "needs_review"


def test_only_a_manufacturer_admin_may_publish():
    with make_client() as client:
        _, second = _two_tenants(client)
        url = f"/api/products/{second['product_id']}/passport/publish"

        _act_as(client, second["manufacturer_id"], role="reviewer")
        assert client.post(url).status_code == 403

        _act_as(client, second["manufacturer_id"], role="manufacturer-admin")
        allowed = client.post(url)
        assert allowed.status_code != 403, allowed.text


def test_a_scoped_upload_must_name_a_product_the_caller_owns():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        unnamed = client.post(
            "/api/documents/upload", files={"file": ("unowned.pdf", b"%PDF-1.4 one")}
        )
        assert unnamed.status_code == 400, unnamed.text

        foreign = client.post(
            "/api/documents/upload",
            files={"file": ("foreign.pdf", b"%PDF-1.4 two")},
            data={"product_id": str(first["product_id"])},
        )
        assert foreign.status_code == 404, foreign.text

        own = client.post(
            "/api/documents/upload",
            files={"file": ("own.pdf", b"%PDF-1.4 three")},
            data={"product_id": str(second["product_id"])},
        )
        assert own.status_code == 201, own.text


def test_demo_mode_still_serves_the_single_seeded_tenant():
    """Without a resolver the app behaves as V0: one tenant, no auth."""
    with make_client() as client:
        first, _ = _two_tenants(client)
        response = client.get(f"/api/products/{first['product_id']}/claims")
        assert response.status_code == 200, response.text
        assert client.get("/api/documents").status_code == 200


def test_edit_cannot_cite_another_tenants_evidence():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        foreign = client.post(
            f"/api/claims/{second['claim_id']}/edit",
            json={"value": 36.0, "evidence_ids": [first["evidence_id"]]},
        )
        assert foreign.status_code == 404, foreign.text

        con = _connect()
        try:
            linked = con.execute(
                "SELECT evidence_id FROM claim_evidence WHERE claim_id = ?",
                (second["claim_id"],),
            ).fetchall()
        finally:
            con.close()
        assert first["evidence_id"] not in {int(row["evidence_id"]) for row in linked}

        own = client.post(
            f"/api/claims/{second['claim_id']}/edit",
            json={"value": 36.0, "evidence_ids": [second["evidence_id"]]},
        )
        assert own.status_code == 200, own.text


def test_assessment_refuses_another_tenants_evidence_even_when_linked():
    """A stale cross-tenant link (from before the guard) must not be assessable."""
    with make_client() as client:
        first, second = _two_tenants(client)
        con = _connect()
        try:
            con.execute(
                "INSERT INTO claim_evidence (claim_id, evidence_id, assessment) "
                "VALUES (?, ?, 'supports')",
                (second["claim_id"], first["evidence_id"]),
            )
            con.commit()
        finally:
            con.close()

        _act_as(client, second["manufacturer_id"])
        foreign = client.post(
            f"/api/claims/{second['claim_id']}/evidence/"
            f"{first['evidence_id']}/assessment",
            json={"assessment": "contradicts", "reason": "not my source"},
        )
        assert foreign.status_code == 404, foreign.text

        own = client.post(
            f"/api/claims/{second['claim_id']}/evidence/"
            f"{second['evidence_id']}/assessment",
            json={"assessment": "supports"},
        )
        assert own.status_code == 200, own.text


def test_manual_claim_cannot_cite_another_tenants_evidence():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        foreign = client.post(
            "/api/claims",
            json={
                "product_id": second["product_id"],
                "field_key": "recycled_content",
                "value": 30,
                "evidence_id": first["evidence_id"],
            },
        )
        assert foreign.status_code == 404, foreign.text

        own = client.post(
            "/api/claims",
            json={
                "product_id": second["product_id"],
                "field_key": "recycled_content",
                "value": 30,
                "evidence_id": second["evidence_id"],
            },
        )
        assert own.status_code == 201, own.text
