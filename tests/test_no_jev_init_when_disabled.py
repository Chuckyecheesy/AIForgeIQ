import time
from pathlib import Path

import pytest

TERMINAL = {"complete", "failed", "unparseable", "parked"}


@pytest.mark.parametrize("mode", ["rule", "unset"])
def test_no_jev_init_when_disabled(tmp_path, monkeypatch, mode):
    import os

    os.environ["LLM_PROFILE"] = "off"
    monkeypatch.delenv("JEV_API_URL", raising=False)
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    if mode == "rule":
        monkeypatch.setenv("JEV_PROFILE", "rule")
        monkeypatch.setenv("JEV_API_URL", "http://localhost:9/jev")
        monkeypatch.setenv("JEV_API_KEY", "dummy-key")
    else:
        monkeypatch.delenv("JEV_PROFILE", raising=False)

    from backend.seed import run_seed

    run_seed()
    from backend.app.config import Settings

    settings = Settings(_env_file=None)

    def _forbidden(*args, **kwargs):
        raise AssertionError("network/jev client constructed while disabled")

    import httpx
    import socket

    import sqlite3

    con = sqlite3.connect(os.environ["DATABASE_PATH"])
    product_id = con.execute("SELECT id FROM products WHERE part_number = 'AMB-230'").fetchone()[0]
    con.close()

    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")

    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app(settings)) as client:
        monkeypatch.setattr(httpx.Client, "__init__", _forbidden)
        monkeypatch.setattr(httpx.AsyncClient, "__init__", _forbidden)
        monkeypatch.setattr(socket, "create_connection", _forbidden)
        content = (tmp_path / "fixtures" / "supplier_declaration_v1.pdf").read_bytes()
        response = client.post(
            "/api/documents/upload",
            files={"file": ("supplier_declaration_v1.pdf", content)},
            data={"product_id": str(product_id)},
        )
        assert response.status_code == 201
        version_ids = [response.json()["version_id"]]
        process = client.post("/api/products/%d/process" % product_id)
        assert process.status_code == 200
        deadline = time.monotonic() + 45.0
        pending = set(version_ids)
        while pending and time.monotonic() < deadline:
            docs = client.get("/api/documents").json()["documents"]
            status_by_version = {v["id"]: v["ingest_status"] for d in docs for v in d["versions"]}
            pending = {vid for vid in pending if status_by_version.get(vid) not in TERMINAL}
            if pending:
                time.sleep(0.05)
        assert not pending
        search = client.get("/api/search", params={"q": "recycled content", "product_id": product_id})
        assert search.status_code == 200
        assert search.json()["results"]
