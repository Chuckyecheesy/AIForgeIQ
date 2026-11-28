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


def _product_id(part="AMB-230"):
    con = _connect()
    row = con.execute("SELECT id FROM products WHERE part_number = ?", (part,)).fetchone()
    con.close()
    return int(row["id"]) if row else None


def _wait_for_versions(client, version_ids, timeout=45.0):
    deadline = time.monotonic() + timeout
    pending = set(version_ids)
    while pending and time.monotonic() < deadline:
        docs = client.get("/api/documents").json()["documents"]
        status_by_version = {v["id"]: v["ingest_status"] for d in docs for v in d["versions"]}
        pending = {vid for vid in pending if status_by_version.get(vid) not in TERMINAL}
        if pending:
            time.sleep(0.05)
    assert not pending


def _upload_and_process(client, product_id, files):
    version_ids = []
    for name, content in files.items():
        response = client.post(
            "/api/documents/upload",
            files={"file": (name, content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids.append(response.json()["version_id"])
    response = client.post("/api/products/%d/process" % product_id)
    assert response.status_code == 200
    _wait_for_versions(client, version_ids)
    return version_ids


def test_search_returns_reranked_evidence_units_with_provenance(tmp_path):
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
        files = {
            "supplier_declaration_v1.pdf": (tmp_path / "fixtures" / "supplier_declaration_v1.pdf").read_bytes(),
            "product_spec_sheet.pdf": (tmp_path / "fixtures" / "product_spec_sheet.pdf").read_bytes(),
        }
        _upload_and_process(client, product_id, files)
        response = client.get("/api/search", params={"q": "recycled content", "product_id": product_id})
        assert response.status_code == 200
        results = response.json()["results"]
        assert isinstance(results, list) and results
        joined = " ".join(r.get("preview", "") for r in results)
        assert "recycled" in joined.lower()
        for r in results:
            assert {"evidence_id", "locator", "preview", "document_id", "version_no"}.issubset(r.keys())
        assert results[0].get("preview")


def test_search_finds_units_across_pdf_and_xlsx(tmp_path):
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
        files = {
            "product_spec_sheet.pdf": (tmp_path / "fixtures" / "product_spec_sheet.pdf").read_bytes(),
            "manufacturing_record.xlsx": (tmp_path / "fixtures" / "manufacturing_record.xlsx").read_bytes(),
        }
        _upload_and_process(client, product_id, files)
        response = client.get("/api/search", params={"q": "net mass", "product_id": product_id})
        assert response.status_code == 200
        results = response.json()["results"]
        assert results
        has_sheet = any(
            isinstance(r.get("locator"), dict) and "sheet" in r["locator"] for r in results
        ) or any(
            isinstance(r.get("locator"), str) and "sheet" in r["locator"] for r in results
        )
        has_page = any(
            isinstance(r.get("locator"), dict) and r["locator"].get("page") is not None for r in results
        )
        assert has_sheet, "no spreadsheet evidence unit in results"
        assert has_page, "no PDF page evidence unit in results"


def test_search_filters_by_product(tmp_path):
    from tests.fixtures.make_fixtures import make_all
    make_all(tmp_path / "fixtures")
    from fastapi.testclient import TestClient
    from backend.app.main import create_app
    import os
    import sqlite3

    from tests.extraction_helpers import create_product

    os.environ["LLM_PROFILE"] = "off"
    from backend.app.config import Settings

    settings = Settings(_env_file=None)
    with TestClient(create_app(settings)) as client:
        product_a = create_product()
        con = sqlite3.connect(os.environ["DATABASE_PATH"])
        manufacturer_id = con.execute("SELECT id FROM manufacturers LIMIT 1").fetchone()[0]
        con.execute(
            "INSERT INTO products (manufacturer_id, part_number, customer_part_number, name, public_id) "
            "VALUES (?, 'AMB-999', 'LH-999', 'bracket jig demo', 'tok999')",
            (manufacturer_id,),
        )
        con.commit()
        con.close()
        product_b = _product_id("AMB-999")
        _upload_and_process(
            client,
            product_a,
            {"product_spec_sheet.pdf": (tmp_path / "fixtures" / "product_spec_sheet.pdf").read_bytes()},
        )
        _upload_and_process(
            client,
            product_b,
            {"plaintext_notes.txt": (tmp_path / "fixtures" / "plaintext_notes.txt").read_bytes()},
        )
        response_a = client.get("/api/search", params={"q": "bracket", "product_id": product_a})
        response_b = client.get("/api/search", params={"q": "bracket", "product_id": product_b})
        assert response_a.status_code == 200 and response_b.status_code == 200
        ids_a = {r["document_id"] for r in response_a.json()["results"]}
        ids_b = {r["document_id"] for r in response_b.json()["results"]}
        assert ids_a and ids_b
        assert ids_a.isdisjoint(ids_b)


def test_search_deterministic_for_identical_queries(tmp_path):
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
        files = {
            "supplier_declaration_v1.pdf": (tmp_path / "fixtures" / "supplier_declaration_v1.pdf").read_bytes(),
        }
        _upload_and_process(client, product_id, files)
        first = client.get("/api/search", params={"q": "recycled content", "product_id": product_id}).json()["results"]
        second = client.get("/api/search", params={"q": "recycled content", "product_id": product_id}).json()["results"]
        assert [r["evidence_id"] for r in first] == [r["evidence_id"] for r in second]
        assert [r["preview"] for r in first] == [r["preview"] for r in second]
