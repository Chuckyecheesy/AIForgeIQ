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


def test_seed_creates_fixture_documents_and_versions(isolated_env):
    _run_seed()
    con = _connect()
    documents = con.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    versions = con.execute("SELECT COUNT(*) FROM document_versions").fetchone()[0]
    assert documents >= 1
    assert versions >= 1
    con.close()


def test_seed_is_idempotent(isolated_env):
    _run_seed()
    _run_seed()
    con = _connect()
    assert con.execute("SELECT COUNT(*) FROM manufacturers").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
    con.close()
