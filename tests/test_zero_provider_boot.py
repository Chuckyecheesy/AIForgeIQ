PDF_BYTES = b"%PDF-1.4\n%-offline boot bytes\n%%EOF\n"


def test_app_boots_with_providers_off_and_jev_family_unset(isolated_env, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    app = create_app()
    assert isinstance(app, FastAPI)
    with TestClient(app) as test_client:
        assert test_client.get("/api/health").status_code == 200
        assert test_client.get("/api/documents").status_code == 200
        check = test_client.post("/api/documents/upload", files={"file": ("probe.pdf", PDF_BYTES)})
        assert check.status_code in (200, 201)


def test_upload_pipeline_runs_without_any_network_client(isolated_env, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    import socket

    def _forbidden(*args, **kwargs):
        raise AssertionError("network client constructed while providers are off")

    monkeypatch.setattr(socket, "create_connection", _forbidden)
    from fastapi.testclient import TestClient
    from backend.app.main import create_app

    with TestClient(create_app()) as test_client:
        response = test_client.post(
            "/api/documents/upload",
            files={"file": ("offline.pdf", PDF_BYTES)},
        )
        assert response.status_code == 201
        assert response.json().get("version_id")
