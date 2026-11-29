"""V1.0 packaging: the deployed package ships BM25 only (D-088).

Two promises are asserted here, because they are the two that make the Lambda
package possible at all:

1. With ``VECTOR_INDEX=off`` the application still answers a search — the dense
   leg is an optimisation, not a prerequisite — and never builds a Chroma client.
2. The API's whole import graph loads **with ``chromadb`` unavailable**, which is
   what the 250 MB package size depends on. That one runs in a subprocess with a
   meta-path finder that refuses the package, because by the time the suite is
   running Chroma is already imported by other tests and ``sys.modules`` would
   say nothing about a fresh container.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

TERMINAL = {"complete", "failed", "unparseable", "parked"}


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
    deadline = time.monotonic() + 45.0
    pending = set(version_ids)
    while pending and time.monotonic() < deadline:
        docs = client.get("/api/documents").json()["documents"]
        status_by_version = {
            v["id"]: v["ingest_status"] for d in docs for v in d["versions"]
        }
        pending = {
            vid for vid in pending if status_by_version.get(vid) not in TERMINAL
        }
        if pending:
            time.sleep(0.05)
    assert not pending


def test_search_still_answers_when_the_vector_index_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    monkeypatch.setenv("VECTOR_INDEX", "off")

    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from backend.app.retrieval.indexing import NullVectorIndex
    from tests.extraction_helpers import create_product
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    settings = Settings(_env_file=None)
    assert settings.vector_index == "off"

    app = create_app(settings)
    with TestClient(app) as client:
        vector_index = app.state.vector_index
        assert isinstance(vector_index, NullVectorIndex)
        assert vector_index.count() == 0
        # The absent dense leg accepts ingestion writes and answers every query
        # with no candidates, so fusion sees one ranking instead of two.
        assert vector_index.search("recycled content") == []
        assert vector_index.for_tenant(1) is vector_index

        product_id = create_product()
        _upload_and_process(
            client,
            product_id,
            {
                "supplier_declaration_v1.pdf": (
                    tmp_path / "fixtures" / "supplier_declaration_v1.pdf"
                ).read_bytes(),
                "product_spec_sheet.pdf": (
                    tmp_path / "fixtures" / "product_spec_sheet.pdf"
                ).read_bytes(),
            },
        )

        response = client.get(
            "/api/search", params={"q": "recycled content", "product_id": product_id}
        )
        assert response.status_code == 200
        results = response.json()["results"]
        assert results, "BM25 returned nothing, so the dense leg is a prerequisite"
        previews = " ".join(r.get("preview", "") for r in results).lower()
        assert "recycled" in previews


def test_the_api_imports_without_the_wheels_the_package_excludes(tmp_path):
    """The package's own claim: nothing in the API imports what §8 leaves out.

    Chroma (and its ONNX/Kubernetes subtree) and PyMuPDF are absent from the API
    package, so the whole import graph has to load with all of them refused —
    including ``onnxruntime``, whose only route into the process was Chroma.
    """

    repo = Path(__file__).resolve().parents[1]
    script = """
import importlib.abc
import sys


EXCLUDED = ("chromadb", "pymupdf", "fitz", "onnxruntime")


class _NotInThePackage(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in EXCLUDED:
            raise ImportError(fullname + " is not part of this package")
        return None


sys.meta_path.insert(0, _NotInThePackage())

import backend.app.main  # noqa: F401  the API's whole import graph
from backend.app.retrieval.indexing import NullVectorIndex, build_vector_index

index = build_vector_index("off", str(sys.argv[1]))
assert isinstance(index, NullVectorIndex)
assert index.search("anything") == []
assert index.count() == 0
assert not [m for m in EXCLUDED if m in sys.modules]
print("ok")
"""
    environment = dict(
        os.environ,
        PYTHONPATH=str(repo),
        LLM_PROFILE="off",
        VECTOR_INDEX="off",
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "chroma")],
        cwd=repo,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    assert "ok" in completed.stdout
    # Nothing was created on disk for an absent index.
    assert not (tmp_path / "chroma").exists()
