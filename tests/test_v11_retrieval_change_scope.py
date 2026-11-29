"""V1.1a — retrieval and change-event isolation (AT-017, second increment).

Same two-tenant setup as ``test_v11_tenancy.py``: a principal resolved for
tenant B, then every retrieval and change-event surface is asked for tenant A's
records. The controls proven here are: search/ask never return another tenant's
evidence (and 404 on its product), the BM25 index a scoped query ranks against
holds only that tenant's units, change events are listed/read/acted on only
inside the tenant, and the investigation agent's own tools cannot read across
the event's product.
"""

import hashlib
import json
import os
import sqlite3

import pytest

from backend.app.agent.tools import ChangeImpactTools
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
            (
                version_id,
                json.dumps({"page": 1}),
                f"{token} passage from the {name} specification",
            ),
        )
        evidence_id = con.execute(
            "SELECT id FROM evidence WHERE document_version_id = ?", (version_id,)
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
            "INSERT INTO claim_evidence (claim_id, evidence_id, assessment) "
            "VALUES (?, ?, 'supports')",
            (claim_id, evidence_id),
        )
        con.execute(
            "INSERT INTO change_events "
            "(document_id, old_version_id, new_version_id, status, kind, field_key) "
            "VALUES (?, ?, ?, 'pending_confirmation', 'revision', 'recycled_content')",
            (document_id, version_id, version_id),
        )
        change_event_id = con.execute(
            "SELECT id FROM change_events WHERE document_id = ?", (document_id,)
        ).fetchone()["id"]
        con.commit()
        return {
            "manufacturer_id": int(manufacturer_id),
            "product_id": int(product_id),
            "document_id": int(document_id),
            "version_id": int(version_id),
            "evidence_id": int(evidence_id),
            "claim_id": int(claim_id),
            "change_event_id": int(change_event_id),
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


def _evidence_ids(results: list[dict]) -> set[int]:
    return {int(item["evidence_id"]) for item in results}


def test_search_returns_only_the_callers_evidence():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        response = client.get("/api/search", params={"q": "zorblat", "top_k": 20})
        assert response.status_code == 200, response.text
        ids = _evidence_ids(response.json()["results"])
        assert second["evidence_id"] in ids
        assert first["evidence_id"] not in ids


def test_search_refuses_another_tenants_product():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        foreign = client.get(
            "/api/search", params={"q": "zorblat", "product_id": first["product_id"]}
        )
        assert foreign.status_code == 404, foreign.text
        own = client.get(
            "/api/search", params={"q": "zorblat", "product_id": second["product_id"]}
        )
        assert own.status_code == 200, own.text


def test_the_scoped_index_is_built_per_tenant():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        assert client.get("/api/search", params={"q": "zorblat"}).status_code == 200
        indexes = client.app.state.bm25_by_tenant
        index = indexes[second["manufacturer_id"]]
        ranked = {str(item) for item in index.search("zorblat", top_k=None)}
        assert str(second["evidence_id"]) in ranked
        assert str(first["evidence_id"]) not in ranked


def test_ask_refuses_another_tenants_product_and_scopes_its_own():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        foreign = client.post(
            "/api/ask", json={"product_id": first["product_id"], "question": "zorblat"}
        )
        assert foreign.status_code == 404, foreign.text

        own = client.post(
            "/api/ask", json={"product_id": second["product_id"], "question": "zorblat"}
        )
        assert own.status_code == 200, own.text
        payload = own.json()
        assert payload["evidence"], payload
        assert first["evidence_id"] not in _evidence_ids(payload["evidence"])


def test_change_events_are_listed_and_read_only_inside_the_tenant():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        listed = client.get("/api/change-events")
        assert listed.status_code == 200, listed.text
        ids = {item["id"] for item in listed.json()["change_events"]}
        assert second["change_event_id"] in ids
        assert first["change_event_id"] not in ids

        assert client.get(f"/api/change-events/{first['change_event_id']}").status_code == 404
        assert (
            client.get(
                f"/api/change-events/{first['change_event_id']}/agent-runs"
            ).status_code
            == 404
        )


def test_change_event_actions_are_scoped_and_role_checked():
    with make_client() as client:
        first, second = _two_tenants(client)
        _act_as(client, second["manufacturer_id"])

        for path in ("investigate", "apply", "resolve"):
            response = client.post(
                f"/api/change-events/{first['change_event_id']}/{path}"
            )
            assert response.status_code == 404, (path, response.text)

        created = client.post(
            "/api/change-events",
            json={
                "product_id": first["product_id"],
                "field_key": "recycled_content",
                "claim_ids": [first["claim_id"]],
            },
        )
        assert created.status_code == 404, created.text

        _act_as(client, second["manufacturer_id"], role="read-only")
        for path in ("investigate", "apply", "resolve"):
            refused = client.post(
                f"/api/change-events/{second['change_event_id']}/{path}"
            )
            assert refused.status_code == 403, (path, refused.text)


def test_the_investigation_agent_cannot_read_across_its_product():
    with make_client() as client:
        first, second = _two_tenants(client)
        session = client.app.state.session_factory()
        try:
            tools = ChangeImpactTools(session, product_id=second["product_id"])

            claims = tools.search_claims()
            assert claims
            assert {item["product_id"] for item in claims} == {second["product_id"]}

            with pytest.raises(ValueError):
                tools.retrieve_evidence([first["evidence_id"]])
            with pytest.raises(ValueError):
                tools.get_document_versions(first["document_id"])

            matches = tools.search_documents("zorblat")
            assert matches
            assert {item["document_id"] for item in matches} == {second["document_id"]}
        finally:
            session.close()
