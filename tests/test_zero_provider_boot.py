PDF_BYTES = b"%PDF-1.4\n%-offline boot bytes\n%%EOF\n"


def test_app_boots_with_providers_off(isolated_env, monkeypatch):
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


def test_chroma_client_is_closed_when_the_lifespan_exits(isolated_env, monkeypatch):
    """A closed client stops its cached Chroma system (D-086).

    Chroma keeps each client's system in a process-wide cache keyed by persist
    path and stops it only when the last client using that path closes. An
    unclosed client per ``create_app()`` therefore leaked one system per boot
    until the process ran out of threads — which is what made the full suite
    fail intermittently with "can't start new thread". The count is asserted
    rather than the cache's key format, which is Chroma's business.
    """
    monkeypatch.setenv("LLM_PROFILE", "off")
    from fastapi.testclient import TestClient
    from chromadb.api.shared_system_client import SharedSystemClient

    from backend.app.main import create_app

    before = len(SharedSystemClient._identifier_to_system)
    app = create_app()

    with TestClient(app) as test_client:
        assert test_client.get("/api/health").status_code == 200
        # The index is built by the lifespan, not by create_app().
        vector_index = app.state.vector_index
        assert vector_index._client is not None
        assert len(SharedSystemClient._identifier_to_system) == before + 1

    # The lifespan has exited: the client is closed and its system stopped.
    assert vector_index._client is None
    assert len(SharedSystemClient._identifier_to_system) == before, (
        "the Chroma system outlived the lifespan: its client was never closed"
    )
