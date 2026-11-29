"""P3 ingestion graph: privacy gate → parse → classify → extract → link → validate.

Runs inside the background worker for one document version. Returns
``(units_written, status)``; ``linking`` means evidence is persisted but not
yet indexed — the caller flips the version to ``complete`` after indexing so
pollers never observe an evidence-complete version that is not searchable.
Terminal alternatives: ``parked`` (noise / privacy deny-list), ``unparseable``,
``failed``.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.ingestion.classification import (
    classify_document,
    contains_internal_markers,
    is_privacy_blocked,
)
from backend.app.ingestion.linking import create_claims
from backend.app.models import Document, DocumentVersion, Evidence
from backend.app.parsing import parse_document
from backend.app.storage import StorageError

TERMINAL_STATUSES = {"complete", "failed", "unparseable", "parked"}


def _filename_for_version(storage_key: str, version_id: int) -> str:
    # Object keys are tenant-prefixed (D-076), so the filename is the basename.
    name = Path(storage_key).name
    prefix = f"{version_id}_"
    if name.startswith(prefix):
        return name[len(prefix):]
    return name


def _discard_stored_bytes(storage, storage_key: str) -> None:
    if not storage_key:
        return
    try:
        storage.delete(storage_key)
    except FileNotFoundError:
        return
    except StorageError:
        # The bytes are already unreachable to the product (a parked version is
        # never served), so a backend hiccup here must not turn a privacy
        # refusal into an ingestion error.
        return


def _park(session: Session, version, document, relevance: str, reason: str) -> None:
    document.relevance = relevance
    document.parked_reason = reason
    version.ingest_status = "parked"
    session.commit()


def ingest_version(
    session: Session,
    version: DocumentVersion,
    document: Document,
    product,
    storage,
    llm,
    judge,
) -> tuple[int, str]:
    filename = _filename_for_version(version.storage_key or "", version.id)

    # Privacy deny-list runs before anything is parsed or indexed.
    if is_privacy_blocked(document.title, filename):
        _discard_stored_bytes(storage, version.storage_key or "")
        _park(session, version, document, "privacy_blocked", "corpus privacy deny-list")
        return 0, "parked"

    try:
        content = storage.read(version.storage_key or "")
    except (OSError, StorageError) as exc:
        version.ingest_status = "failed"
        version.ingest_error = f"storage read error: {exc}"
        session.commit()
        return 0, "failed"

    # Provenance is the product's promise: the bytes parsed must be the bytes the
    # version row names. A presigned upload declares sha256 in the browser, so
    # this is the server recomputing it rather than trusting the client (D-087).
    # A mismatch is not a retryable accident — the bytes are discarded and the
    # version fails, because evidence from the wrong file is worse than none.
    actual = hashlib.sha256(content).hexdigest()
    if version.sha256 and actual != version.sha256:
        _discard_stored_bytes(storage, version.storage_key or "")
        version.ingest_status = "failed"
        version.ingest_error = (
            "uploaded bytes do not match the declared sha256 "
            f"(declared {version.sha256[:12]}…, received {actual[:12]}…)"
        )
        session.commit()
        return 0, "failed"
    if not version.sha256:
        version.sha256 = actual

    version.ingest_status = "parsing"
    session.commit()

    try:
        parsed = parse_document(filename, content, mime_type=version.mime_type)
    except Exception as exc:  # noqa: BLE001 - never leave a version stuck in parsing
        version.ingest_status = "failed"
        version.ingest_error = f"parse error: {exc}"
        session.commit()
        return 0, "failed"

    # Bytes that are not text at all: nothing to extract, and writing them would
    # fail on Postgres (NUL is not a legal text character). Parked, not failed —
    # the upload is a fact the operator should see, with the reason.
    unsupported_reason = parsed.get("unsupported_reason")
    if unsupported_reason:
        _park(session, version, document, "unsupported", unsupported_reason)
        return 0, "parked"

    units = parsed.get("units") or []
    page_count = parsed.get("page_count")
    if page_count is not None:
        version.page_count = page_count
    if not units:
        version.ingest_status = "unparseable"
        session.commit()
        return 0, "unparseable"

    combined_text = "\n".join(str(unit.get("text") or "") for unit in units)

    # Second layer: a parser can still hand back a passage with a NUL in it (a
    # PDF text stream, a spreadsheet cell). No text column accepts one, so the
    # invariant is enforced here, before any evidence row is built.
    if "\x00" in combined_text:
        _park(
            session,
            version,
            document,
            "unsupported",
            "binary content (NUL bytes in extracted text)",
        )
        return 0, "parked"

    if contains_internal_markers(combined_text):
        _discard_stored_bytes(storage, version.storage_key or "")
        _park(
            session,
            version,
            document,
            "privacy_blocked",
            "internal-only markers in extracted text",
        )
        return 0, "parked"

    classification = classify_document(document.title, units)
    document.doc_type = classification["doc_type"]
    document.language = classification["language"]
    document.relevance = classification["relevance"]
    document.parked_reason = classification["parked_reason"]
    if classification["relevance"] != "relevant":
        version.ingest_status = "parked"
        session.commit()
        return 0, "parked"

    version.ingest_status = "extracting"
    session.commit()

    rows: list[Evidence] = []
    for unit in units:
        row = Evidence(
            document_version_id=version.id,
            locator_type=unit["locator_type"],
            locator=unit["locator"],
            char_start=unit["char_start"],
            char_end=unit["char_end"],
            text=unit["text"],
            text_en=unit.get("text_en"),
            unit_hash=unit["unit_hash"],
        )
        session.add(row)
        rows.append(row)
    session.flush()

    version.ingest_status = "linking"
    session.commit()

    if product is not None and llm is not None:
        evidence_units = [
            {
                "id": row.id,
                "text": row.text or "",
                "locator_type": row.locator_type,
                "locator": row.locator,
            }
            for row in rows
        ]
        candidates = llm.extract_claims(
            evidence_units,
            part_number=product.part_number,
            doc_type=document.doc_type,
        )
        if candidates:
            create_claims(
                session,
                product=product,
                version=version,
                candidates=candidates,
                judge=judge,
                doc_type=document.doc_type,
            )
            session.commit()
            # A disagreement with an already-verified claim opens a bounded
            # cross-document event; nothing else does (D-048).
            from backend.app.change_detection import auto_open_cross_document_events

            auto_open_cross_document_events(
                session, product_id=product.id, version_id=version.id
            )

    return len(rows), "linking"
