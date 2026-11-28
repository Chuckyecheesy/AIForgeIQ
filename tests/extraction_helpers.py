"""Shared helpers for the Phase 3 (extraction & evidence intelligence) suites.

The helpers create the demo product row directly instead of running
``backend.seed.run_seed``: the P3 claim assertions must observe only the
document versions a test uploads, never the seeded placeholder documents.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time

MANUFACTURER_NAME = "Avonbrook Precision Works (Example) Inc."
MANUFACTURER_ADDRESS = "77 Millrace Industrial Road, Stratford, ON N5A 9Z9, Canada"

TERMINAL = {"complete", "failed", "unparseable", "parked"}


def connect():
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def make_client():
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app

    return TestClient(create_app(Settings(_env_file=None)))


def create_product(part_number="AMB-230", customer_part_number="LH-SB-0230"):
    """Insert the demo product once the app lifespan has created the tables."""
    con = connect()
    try:
        row = con.execute("SELECT id FROM manufacturers LIMIT 1").fetchone()
        if row is None:
            con.execute(
                "INSERT INTO manufacturers (name, legal_address) VALUES (?, ?)",
                (MANUFACTURER_NAME, MANUFACTURER_ADDRESS),
            )
            row = con.execute("SELECT id FROM manufacturers LIMIT 1").fetchone()
        manufacturer_id = int(row["id"])
        con.execute(
            "INSERT INTO products "
            "(manufacturer_id, part_number, customer_part_number, name, public_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                manufacturer_id,
                part_number,
                customer_part_number,
                "TIG-welded aluminium sensor bracket",
                "p3-test-" + part_number.lower(),
            ),
        )
        product = con.execute(
            "SELECT id FROM products WHERE part_number = ?", (part_number,)
        ).fetchone()
        con.commit()
        return int(product["id"])
    finally:
        con.close()


def upload(client, path, product_id):
    response = client.post(
        "/api/documents/upload",
        files={"file": (path.name, path.read_bytes())},
        data={"product_id": str(product_id)},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "document_id": int(body["document_id"]),
        "version_id": int(body["version_id"]),
    }


def process(client, product_id):
    response = client.post("/api/products/%d/process" % product_id)
    assert response.status_code == 200, response.text
    queued = response.json()["queued_versions"]
    assert queued, "no queued versions were handed to the ingestion worker"
    return queued


def wait_for_versions(client, version_ids, timeout=120.0):
    deadline = time.monotonic() + timeout
    pending = set(version_ids)
    status_by_version: dict[int, str] = {}
    while pending and time.monotonic() < deadline:
        documents = client.get("/api/documents").json()["documents"]
        status_by_version = {
            version["id"]: version["ingest_status"]
            for document in documents
            for version in document["versions"]
        }
        pending = {
            version_id
            for version_id in pending
            if status_by_version.get(version_id) not in TERMINAL
        }
        if pending:
            time.sleep(0.05)
    assert not pending, "ingestion never reached a terminal state: %r" % (pending,)
    return status_by_version


def claims(client, product_id):
    response = client.get("/api/products/%d/claims" % product_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body.get("claims"), list), body
    return body["claims"]


def wait_for_claims(client, product_id, timeout=120.0):
    deadline = time.monotonic() + timeout
    found: list[dict] = []
    while time.monotonic() < deadline:
        found = claims(client, product_id)
        if found:
            return found
        time.sleep(0.05)
    assert found, "no claims were extracted (LLM_PROFILE=mock)"
    return found


def evidence_for(client, claim_id):
    response = client.get("/api/claims/%d/evidence" % claim_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body.get("evidence"), list), body
    return body["evidence"]


def value_text(claim):
    value = claim.get("value")
    if value is None:
        return ""
    if isinstance(value, dict):
        for key in ("value", "text", "normalized"):
            if value.get(key) is not None:
                return str(value[key])
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def field_claims(claim_list, field_key):
    return [claim for claim in claim_list if claim.get("field_key") == field_key]


def is_gap(claim):
    meta = claim.get("extraction_meta")
    if not isinstance(meta, dict):
        meta = {}
    if claim.get("is_gap") is True or meta.get("is_gap") is True:
        return True
    return claim.get("value") is None
