"""POST /api/products/{id}/process — in-process background ingestion worker.

Parses queued document versions into immutable evidence units, indexes them
(BM25 + Chroma), and only then flips the version to ``complete`` so pollers
never observe an evidence-complete version that is not yet searchable.

Status machine: queued → parsing → extracting → linking → complete
(terminal alternatives: failed, unparseable, parked).
"""

from __future__ import annotations

import threading
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentVersion, Evidence
from backend.app.parsing import parse_document

router = APIRouter()

TERMINAL_STATUSES = {"complete", "failed", "unparseable", "parked"}


def _filename_for_version(storage_key: str, version_id: int) -> str:
    prefix = f"{version_id}_"
    if storage_key.startswith(prefix):
        return storage_key[len(prefix):]
    return storage_key


def _process_version(
    session: Session, version: DocumentVersion, upload_dir: str
) -> tuple[int, str]:
    """Parse one document version and persist its evidence units.

    Returns ``(units_inserted, status)``. A ``linking`` status means the
    evidence is persisted but not yet indexed; the caller flips it to
    ``complete`` after indexing succeeds.
    """
    storage_path = Path(upload_dir) / version.storage_key
    try:
        content = storage_path.read_bytes()
    except OSError as exc:
        version.ingest_status = "failed"
        version.ingest_error = f"storage read error: {exc}"
        session.commit()
        return 0, "failed"

    filename = _filename_for_version(version.storage_key or "", version.id)

    version.ingest_status = "parsing"
    session.commit()

    try:
        result = parse_document(filename, content, mime_type=version.mime_type)
    except Exception as exc:  # noqa: BLE001 - defensive: never leave a version stuck in parsing
        version.ingest_status = "failed"
        version.ingest_error = f"parse error: {exc}"
        session.commit()
        return 0, "failed"

    units = result.get("units") or []
    page_count = result.get("page_count")
    if page_count is not None:
        version.page_count = page_count

    if not units:
        version.ingest_status = "unparseable"
        session.commit()
        return 0, "unparseable"

    version.ingest_status = "extracting"
    session.commit()

    for unit in units:
        session.add(
            Evidence(
                document_version_id=version.id,
                locator_type=unit["locator_type"],
                locator=unit["locator"],
                char_start=unit["char_start"],
                char_end=unit["char_end"],
                text=unit["text"],
                text_en=unit.get("text_en"),
                unit_hash=unit["unit_hash"],
            )
        )
    version.ingest_status = "linking"
    session.commit()
    return len(units), "linking"


def _load_units_for_indexing(engine, version_id: int) -> list[dict]:
    """Load a version's stored evidence as retrieval index records."""
    with Session(engine) as session:
        rows = session.scalars(
            select(Evidence)
            .where(Evidence.document_version_id == version_id)
            .order_by(Evidence.id)
        ).all()
        document = session.execute(
            select(Document)
            .join(DocumentVersion, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id == version_id)
        ).scalar_one_or_none()
        units: list[dict] = []
        for row in rows:
            metadata: dict = {
                "document_version_id": row.document_version_id,
                "document_id": document.id if document is not None else None,
                "product_id": document.product_id if document is not None else None,
                "locator_type": row.locator_type,
                "doc_type": document.doc_type if document is not None else None,
                "language": document.language if document is not None else None,
            }
            units.append(
                {
                    "id": row.id,
                    "text": row.text or "",
                    "metadata": {
                        key: value for key, value in metadata.items() if value is not None
                    },
                }
            )
    return units


def _ingest_product(app, version_ids: list[int]) -> None:
    """Background worker: parse and index all queued versions of a product."""
    engine = app.state.engine
    upload_dir = app.state.upload_dir
    lock = app.state.retrieval_lock
    bm25_index = app.state.bm25_index
    vector_index = app.state.vector_index

    with Session(engine) as session:
        versions = session.scalars(
            select(DocumentVersion).where(DocumentVersion.id.in_(version_ids))
        ).all()
        by_id = {version.id: version for version in versions}

    for version_id in version_ids:
        version = by_id.get(version_id)
        if version is None or version.ingest_status in TERMINAL_STATUSES:
            continue

        with Session(engine) as session:
            current = session.get(DocumentVersion, version_id)
            if current is None:
                continue
            inserted, status = _process_version(session, current, upload_dir)

        if status != "linking" or inserted <= 0:
            continue

        new_units = _load_units_for_indexing(engine, version_id)
        with lock:
            bm25_index.add(new_units)
            vector_index.add(new_units)

        with Session(engine) as session:
            current = session.get(DocumentVersion, version_id)
            if current is not None:
                current.ingest_status = "complete"
                current.ingest_error = None
                session.commit()

    with Session(engine) as session:
        for version_id in version_ids:
            current = session.get(DocumentVersion, version_id)
            if current is not None and current.ingest_status not in TERMINAL_STATUSES:
                current.ingest_status = "failed"
                current.ingest_error = "ingestion did not reach a terminal state"
                session.add(current)
        session.commit()


@router.post("/api/products/{product_id}/process")
def process_product(request: Request, product_id: int = PathParam(...)):
    session = request.app.state.session_factory()
    try:
        versions = session.scalars(
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(Document.product_id == product_id)
        ).all()
        # Newest uploads first: the operator's just-uploaded document leads.
        queued = sorted(
            (v.id for v in versions if v.ingest_status == "queued"), reverse=True
        )
    finally:
        session.close()

    if not queued:
        return JSONResponse({"queued_versions": []})

    thread = threading.Thread(
        target=_ingest_product,
        args=(request.app, queued),
        daemon=True,
    )
    thread.start()
    return JSONResponse({"queued_versions": queued}, status_code=200)
