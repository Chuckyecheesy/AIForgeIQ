"""V1.0 presigned uploads and the ingest-side sha256 check (D-087).

The bucket is stubbed: ``StubBucketStorage`` is the local tree plus a
``presign_put``, so these tests prove the route's decisions and the byte-level
integrity check without an AWS client, credentials or network.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import pytest

from backend.app.storage import LocalStorage

PDF_BYTES = b"%PDF-1.4\n%-presigned upload bytes 0123456789\n%%EOF\n"
DIGEST = hashlib.sha256(PDF_BYTES).hexdigest()
OTHER_BYTES = b"%PDF-1.4\n%-a different document entirely\n%%EOF\n"


class StubBucketStorage(LocalStorage):
    """The local tree plus a presign, so no AWS client is constructed."""

    backend = "s3"

    def __init__(self, root):
        super().__init__(root)
        self.presigned: list[str] = []

    def presign_put(self, key, *, expires_in: int = 900) -> str:
        self.presigned.append(key)
        return f"https://bucket.example.invalid/{key}?signature=stub&expires={expires_in}"


def _connect():
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _app_with_bucket(**overrides):
    from backend.app.config import Settings
    from backend.app.main import create_app

    app = create_app(Settings(**overrides))
    storage = StubBucketStorage(os.environ["UPLOAD_DIR"])
    app.state.storage = storage
    return app, storage


def _payload(**overrides):
    body = {
        "filename": "AMB-230_Supplier_Declaration.pdf",
        "sha256": DIGEST,
        "size_bytes": len(PDF_BYTES),
        "mime_type": "application/pdf",
    }
    body.update(overrides)
    return body


@pytest.fixture
def client(isolated_env):
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


def test_presign_without_a_bucket_answers_503_and_creates_nothing(client):
    response = client.post("/api/documents/presign", json=_payload())
    assert response.status_code == 503
    assert "S3_BUCKET" in response.json()["detail"]

    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    con.close()


def test_presign_allocates_a_tenant_prefixed_key_and_no_bytes(isolated_env):
    from fastapi.testclient import TestClient

    app, storage = _app_with_bucket()
    with TestClient(app) as api:
        response = api.post("/api/documents/presign", json=_payload())
        assert response.status_code == 201
        body = response.json()

    assert body["upload"]["method"] == "PUT"
    assert body["upload"]["url"].startswith("https://bucket.example.invalid/")
    assert body["storage_key"].startswith("unowned/")
    assert body["version_no"] == 1
    # The key was signed once, and it is the key the row carries.
    assert storage.presigned == [body["storage_key"]]
    # Nothing was written: the browser has not sent the bytes yet.
    assert not (Path(os.environ["UPLOAD_DIR"]) / body["storage_key"]).exists()

    con = _connect()
    row = con.execute(
        "SELECT ingest_status, sha256, storage_key FROM document_versions"
    ).fetchone()
    assert row["ingest_status"] == "queued"
    assert row["sha256"] == DIGEST
    assert row["storage_key"] == body["storage_key"]
    con.close()


def test_presign_dedupes_identical_bytes(isolated_env):
    from fastapi.testclient import TestClient

    app, _ = _app_with_bucket()
    with TestClient(app) as api:
        first = api.post("/api/documents/presign", json=_payload())
        second = api.post("/api/documents/presign", json=_payload())
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json()["result"] == "already_ingested"

    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 1
    con.close()


def test_presign_asks_for_confirmation_when_the_title_is_known(isolated_env):
    from fastapi.testclient import TestClient

    app, _ = _app_with_bucket()
    with TestClient(app) as api:
        first = api.post("/api/documents/upload", files={"file": ("spec.pdf", PDF_BYTES)})
        assert first.status_code == 201
        response = api.post(
            "/api/documents/presign",
            json=_payload(
                filename="spec.pdf", sha256=hashlib.sha256(OTHER_BYTES).hexdigest()
            ),
        )
        assert response.status_code == 200
        body = response.json()
        assert body["result"] == "needs_confirmation"
        assert body["matched_documents"][0]["document_id"] == first.json()["document_id"]

    con = _connect()
    # Only the multipart version exists; a refusal stores nothing.
    assert con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 1
    con.close()


def test_presign_refuses_a_file_over_the_limit(isolated_env):
    from fastapi.testclient import TestClient

    app, _ = _app_with_bucket(max_upload_bytes=10)
    with TestClient(app) as api:
        response = api.post("/api/documents/presign", json=_payload())
    assert response.status_code == 413

    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0] == 0
    con.close()


def test_presign_refuses_a_sha256_that_is_not_a_digest(isolated_env):
    from fastapi.testclient import TestClient

    app, _ = _app_with_bucket()
    with TestClient(app) as api:
        response = api.post("/api/documents/presign", json=_payload(sha256="not-a-hash"))
    assert response.status_code == 400


def test_ingest_discards_bytes_that_do_not_match_the_declared_sha256(isolated_env):
    """The declared digest is a claim; the server recomputes it before evidence."""
    from fastapi.testclient import TestClient

    from backend.app.ingestion.execution import process_version

    app, storage = _app_with_bucket()
    with TestClient(app) as api:
        created = api.post("/api/documents/presign", json=_payload()).json()
        # The browser "PUTs" bytes that are not what it declared.
        storage.write(created["storage_key"], b"%PDF-1.4\n%-tampered\n%%EOF\n")
        status = process_version(app, created["version_id"])

    assert status == "failed"
    # Mismatched bytes are discarded rather than kept and parsed.
    assert not (Path(os.environ["UPLOAD_DIR"]) / created["storage_key"]).exists()

    con = _connect()
    row = con.execute(
        "SELECT ingest_status, ingest_error FROM document_versions WHERE id = ?",
        (created["version_id"],),
    ).fetchone()
    assert row["ingest_status"] == "failed"
    assert "sha256" in row["ingest_error"]
    con.close()


def test_dispatch_is_a_no_op_without_a_function_name():
    from backend.app.config import Settings
    from backend.app.dispatch import IN_APP, dispatch_ingest

    assert dispatch_ingest(Settings(_env_file=None)) == IN_APP
