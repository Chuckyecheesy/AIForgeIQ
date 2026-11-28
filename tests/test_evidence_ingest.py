import json
import sqlite3
import time
from pathlib import Path

import pytest

TERMINAL = {"complete", "failed", "unparseable", "parked"}


def _connect():
    import os

    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _product_id():
    con = _connect()
    row = con.execute("SELECT id FROM products WHERE part_number = 'AMB-230'").fetchone()
    con.close()
    return int(row["id"])


def _wait_for_versions(client, version_ids, timeout=45.0):
    deadline = time.monotonic() + timeout
    pending = set(version_ids)
    while pending and time.monotonic() < deadline:
        docs = client.get("/api/documents").json()["documents"]
        status_by_version = {v["id"]: v["ingest_status"] for d in docs for v in d["versions"]}
        pending = {vid for vid in pending if status_by_version.get(vid) not in TERMINAL}
        if pending:
            time.sleep(0.05)
    assert not pending, "ingest did not reach terminal state: %r" % pending


def _process(client, product_id):
    response = client.post("/api/products/%d/process" % product_id)
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body.get("queued_versions"), list)
    return body["queued_versions"]


def test_process_parses_documents_into_evidence_units(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    from tests.extraction_helpers import create_product

    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os

    os.environ["LLM_PROFILE"] = "off"
    settings = None
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        for name in ("supplier_declaration_v1.pdf", "product_spec_sheet.pdf"):
            content = (tmp_path / "fixtures" / name).read_bytes()
            response = client.post(
                "/api/documents/upload",
                files={"file": (name, content)},
                data={"product_id": str(product_id)},
            )
            assert response.status_code == 201
        mfg = tmp_path / "fixtures" / "manufacturing_record.xlsx"
        content = mfg.read_bytes()
        response = client.post(
            "/api/documents/upload",
            files={"file": ("manufacturing_record.xlsx", content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids = _process(client, product_id)
        _wait_for_versions(client, version_ids)
        con = _connect()
        rows = con.execute(
            "SELECT id, document_version_id, locator_type, locator, char_start, char_end, text, unit_hash "
            "FROM evidence"
        ).fetchall()
        assert len(rows) > 0
        for row in rows:
            assert row["document_version_id"]
            assert row["locator_type"] in {"page", "sheet", "row", "cell", "url", "line"}
            locator = row["locator"]
            if isinstance(locator, str):
                locator = json.loads(locator)
            assert isinstance(locator, dict)
            assert row["char_end"] > row["char_start"] >= 0
            assert row["text"]
            assert len(row["unit_hash"]) == 64
        con.close()


def test_at003_partial_provenance_units_exist(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    from tests.extraction_helpers import create_product

    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os

    os.environ["LLM_PROFILE"] = "off"
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        content = (tmp_path / "fixtures" / "product_spec_sheet.pdf").read_bytes()
        response = client.post(
            "/api/documents/upload",
            files={"file": ("product_spec_sheet.pdf", content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids = _process(client, product_id)
        _wait_for_versions(client, version_ids)
        con = _connect()
        rows = con.execute(
            "SELECT e.locator_type, e.locator, e.text "
            "FROM evidence e JOIN document_versions dv ON e.document_version_id = dv.id"
        ).fetchall()
        pages = set()
        for row in rows:
            loc = row["locator"]
            if isinstance(loc, str):
                loc = json.loads(loc)
            if row["locator_type"] == "page" and "page" in loc:
                pages.add(loc["page"])
        assert 1 in pages and 2 in pages
        con.close()


def test_xlsx_evidence_carry_per_sheet_provenance(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    from tests.extraction_helpers import create_product

    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os

    os.environ["LLM_PROFILE"] = "off"
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        content = (tmp_path / "fixtures" / "manufacturing_record.xlsx").read_bytes()
        response = client.post(
            "/api/documents/upload",
            files={"file": ("manufacturing_record.xlsx", content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids = _process(client, product_id)
        _wait_for_versions(client, version_ids)
        con = _connect()
        sheets = set()
        for row in con.execute("SELECT locator FROM evidence").fetchall():
            loc = row["locator"]
            if isinstance(loc, str):
                loc = json.loads(loc)
            if isinstance(loc, dict) and "sheet" in loc:
                sheets.add(loc["sheet"])
        assert sheets == {"AMB-230", "AMB-210"}
        con.close()


def test_unparseable_scan_is_parked_not_indexed(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    from tests.extraction_helpers import create_product

    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os

    os.environ["LLM_PROFILE"] = "off"
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        content = (tmp_path / "fixtures" / "blank_scan.pdf").read_bytes()
        response = client.post(
            "/api/documents/upload",
            files={"file": ("blank_scan.pdf", content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids = _process(client, product_id)
        _wait_for_versions(client, version_ids)
        con = _connect()
        version_id = version_ids[0]
        status = con.execute(
            "SELECT ingest_status FROM document_versions WHERE id = ?", (version_id,)
        ).fetchone()["ingest_status"]
        assert status == "unparseable"
        count = con.execute(
            "SELECT COUNT(*) FROM evidence WHERE document_version_id = ?", (version_id,)
        ).fetchone()[0]
        assert count == 0
        docs = client.get("/api/documents").json()["documents"]
        statuses = [v["ingest_status"] for d in docs for v in d["versions"]]
        assert "unparseable" in statuses
        con.close()


def test_same_bytes_reupload_after_processing_is_rejected(tmp_path):
    from tests.fixtures.make_fixtures import make_all

    from tests.extraction_helpers import create_product

    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os

    os.environ["LLM_PROFILE"] = "off"
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        content = (tmp_path / "fixtures" / "supplier_declaration_v1.pdf").read_bytes()
        first = client.post(
            "/api/documents/upload",
            files={"file": ("supplier_declaration_v1.pdf", content)},
            data={"product_id": str(product_id)},
        )
        assert first.status_code == 201
        version_ids = _process(client, product_id)
        _wait_for_versions(client, version_ids)
        con = _connect()
        before = con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        con.close()
        second = client.post(
            "/api/documents/upload",
            files={"file": ("supplier_declaration_v1.pdf", content)},
            data={"product_id": str(product_id)},
        )
        assert second.status_code == 200
        assert second.json().get("result") == "already_ingested"
        con = _connect()
        after = con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        assert after == before
        con.close()
