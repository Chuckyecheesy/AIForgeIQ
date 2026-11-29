"""A binary or undecodable upload is parked as unsupported, not failed mid-insert.

SQLite stored whatever the plaintext fallback decoded — replacement characters
and NULs included — so a file that is not text looked ingested. Postgres rejects
NUL in a text column, and the failure landed inside the evidence insert, leaving
the version ``failed`` with a driver traceback and nothing an operator could act
on. The parser now reports such bytes, and the pipeline parks the version with a
reason: recorded, visible, extractable-nothing, and no evidence rows.

The NUL invariant is enforced twice — once on the raw bytes before decoding, and
once on the extracted text before any evidence row is built — because a parser
can also hand back a stray NUL from a PDF stream or a spreadsheet cell.
"""

from __future__ import annotations

from tests.extraction_helpers import (
    connect,
    create_product,
    make_client,
    process,
    upload,
    wait_for_versions,
)

# A JPEG header inside an old-spreadsheet name: the shape of the file that broke
# ingestion on Postgres.
BINARY = (
    b"\x89PNG\r\n\x1a\n"
    + b"\x00" * 40
    + b"\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    + b"Fictitious oven log written by a scanner\x00" * 32
)


def _document_for(client, document_id):
    documents = client.get("/api/documents").json()["documents"]
    return next(document for document in documents if document["id"] == document_id)


def _evidence_count(version_id):
    con = connect()
    try:
        return con.execute(
            "SELECT COUNT(*) FROM evidence WHERE document_version_id = ?", (version_id,)
        ).fetchone()[0]
    finally:
        con.close()


def _ingest(tmp_path, name: str, content: bytes):
    """Upload, drain and wait; returns (document, status, evidence rows)."""
    path = tmp_path / name
    path.write_bytes(content)
    with make_client() as client:
        product_id = create_product()
        uploaded = upload(client, path, product_id)
        statuses = wait_for_versions(client, process(client, product_id))
        return (
            _document_for(client, uploaded["document_id"]),
            statuses[uploaded["version_id"]],
            _evidence_count(uploaded["version_id"]),
        )


def test_binary_upload_is_parked_as_unsupported_with_a_reason(isolated_env, tmp_path):
    document, status, evidence_rows = _ingest(tmp_path, "Oven_Log_Jun-Jul2026.xls", BINARY)

    assert status == "parked", "binary bytes must be parked, not failed or ingested"
    assert document["relevance"] == "unsupported"
    assert "binary" in (document["parked_reason"] or "").lower()
    assert evidence_rows == 0, "no evidence may be written for an unreadable file"


def test_a_binary_file_declared_as_text_is_parked_too(isolated_env, tmp_path):
    document, status, evidence_rows = _ingest(tmp_path, "scan.txt", BINARY)

    assert status == "parked"
    assert document["relevance"] == "unsupported"
    assert evidence_rows == 0


def test_utf16_text_is_not_mistaken_for_binary(isolated_env, tmp_path):
    """A real text document in UTF-16 is a BOM away from the same NUL bytes."""
    text = (
        "Recycled content declaration — product spec sheet\r\n"
        "Alloy: 6061-T6 aluminium\r\n"
        "Recycled content: 30 %\r\n"
    )
    document, status, evidence_rows = _ingest(
        tmp_path, "supplier_declaration_utf16.txt", text.encode("utf-16")
    )

    assert status == "complete", f"parked for the wrong reason: {document['parked_reason']!r}"
    assert document["relevance"] == "relevant"
    assert evidence_rows > 0
