import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

PDF_BYTES = b"%PDF-1.4\n%-demo corpus bytes for AMB-230 tests 0123456789\n%%EOF\n"


@pytest.fixture
def client(isolated_env):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def _connect():
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _upload(client, filename="AMB-230_Demo_Spec.pdf", content=PDF_BYTES, **form):
    return client.post("/api/documents/upload", files={"file": (filename, content)}, data=form)


def test_health_reports_status(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body.get("status") == "ok"
    # The deploy gate reads these two: which build is answering, and whether a
    # signed-in call can work at all (D-100).
    assert body.get("build")
    assert body.get("auth") == {"tenancy": "demo", "provider": "demo"}


def test_upload_creates_immutable_version(client, isolated_env):
    response = _upload(client)
    assert response.status_code == 201
    body = response.json()
    assert isinstance(body.get("document_id"), int)
    assert isinstance(body.get("version_id"), int)

    con = _connect()
    rows = con.execute(
        "SELECT version_no, sha256, storage_key, ingest_status FROM document_versions"
    ).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["version_no"] == 1
    assert row["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    assert row["ingest_status"] == "queued"
    assert row["storage_key"]

    stored = Path(os.environ["UPLOAD_DIR"]) / row["storage_key"]
    assert stored.is_file()
    assert stored.read_bytes() == PDF_BYTES
    con.close()


def test_identical_reupload_is_already_ingested(client, isolated_env):
    first = _upload(client)
    assert first.status_code == 201
    second = _upload(client)
    assert second.status_code == 200
    assert second.json().get("result") == "already_ingested"

    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
    original = con.execute("SELECT sha256, storage_key FROM document_versions").fetchone()
    assert original["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    con.close()


def test_upload_accepts_product_link(client, isolated_env):
    from backend.seed import run_seed

    run_seed()
    con = _connect()
    product_id = con.execute("SELECT id FROM products WHERE part_number = 'AMB-230'").fetchone()[0]

    response = _upload(client, product_id=str(product_id))
    assert response.status_code == 201
    document_id = response.json()["document_id"]

    stored_product = con.execute(
        "SELECT product_id FROM documents WHERE id = ?", (document_id,)
    ).fetchone()
    assert stored_product is not None
    assert stored_product["product_id"] == product_id
    con.close()


def test_list_documents_exposes_versions_and_ingest_status(client, isolated_env):
    assert _upload(client).status_code == 201
    response = client.get("/api/documents")
    assert response.status_code == 200
    documents = response.json().get("documents")
    assert isinstance(documents, list)
    assert len(documents) == 1
    entry = documents[0]
    assert entry.get("id")
    versions = entry.get("versions")
    assert isinstance(versions, list)
    assert len(versions) == 1
    assert versions[0].get("ingest_status")
    assert versions[0].get("sha256")


def test_cors_allows_frontend_origin(client):
    response = client.options(
        "/api/documents",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert response.status_code in (200, 204)
    allow_origin = response.headers.get("access-control-allow-origin")
    assert allow_origin in ("http://localhost:3000", "*")
