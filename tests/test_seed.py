import os
import sqlite3


def _run_seed():
    from backend.seed import run_seed

    run_seed()


def _connect():
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def test_seed_creates_demo_manufacturer_and_product(isolated_env):
    _run_seed()
    con = _connect()
    manufacturers = con.execute("SELECT name, legal_address FROM manufacturers").fetchall()
    assert len(manufacturers) == 1
    assert manufacturers[0]["name"] == "Avonbrook Precision Works (Example) Inc."
    assert manufacturers[0]["legal_address"]
    products = con.execute(
        "SELECT part_number, customer_part_number, public_id FROM products"
    ).fetchall()
    assert len(products) == 1
    assert products[0]["part_number"] == "AMB-230"
    assert products[0]["customer_part_number"] == "LH-SB-0230"
    assert products[0]["public_id"]
    con.close()


def test_seed_fabricates_no_documents(isolated_env):
    """A seeded stand-in shares the real corpus file's logical title, so the demo's
    first upload would ask for version confirmation it can never justify (D-020)."""
    _run_seed()
    con = _connect()
    documents = con.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    versions = con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0]
    assert documents == 0, "the seed must not fabricate corpus documents"
    assert versions == 0
    con.close()


def test_first_corpus_upload_after_seed_is_a_new_document(isolated_env):
    """The demo uploads the corpus into a freshly seeded DB: the first file must
    become a new document, not a version-confirmation prompt (D-020)."""
    from tests.extraction_helpers import make_client
    from tests.fixtures.make_fixtures import make_all

    fixtures = isolated_env / "fixtures"
    make_all(fixtures)
    _run_seed()

    with make_client() as client:
        response = client.post(
            "/api/documents/upload",
            files={
                "file": (
                    "supplier_declaration_v1.pdf",
                    (fixtures / "supplier_declaration_v1.pdf").read_bytes(),
                )
            },
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body.get("result") is None, body
        assert body["document_id"] and body["version_id"]

        documents = client.get("/api/documents").json()["documents"]
        assert len(documents) == 1
        assert documents[0]["versions"][0]["version_no"] == 1


def test_seed_is_idempotent(isolated_env):
    _run_seed()
    _run_seed()
    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
    con.close()
