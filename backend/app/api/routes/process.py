"""POST /api/products/{id}/process — in-process background ingestion worker.

Runs the P3 ingestion graph (privacy gate → parse → classify → extract → link →
validate) for every queued version of a product, indexes the persisted evidence
units (BM25 + Chroma), and only then flips the version to ``complete`` so
pollers never observe an evidence-complete version that is not yet searchable.

Status machine: queued → parsing → extracting → linking → complete
(terminal alternatives: failed, unparseable, parked).
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.ingestion.pipeline import TERMINAL_STATUSES, ingest_version
from backend.app.models import Document, DocumentVersion, Evidence, Product

router = APIRouter()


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
    """Background worker: ingest and index all queued versions of a product."""
    engine = app.state.engine
    upload_dir = app.state.upload_dir
    lock = app.state.retrieval_lock
    bm25_index = app.state.bm25_index
    vector_index = app.state.vector_index
    llm = app.state.llm_provider
    judge = app.state.judge

    for version_id in version_ids:
        with Session(engine) as session:
            current = session.get(DocumentVersion, version_id)
            if current is None or current.ingest_status in TERMINAL_STATUSES:
                continue
            document = session.get(Document, current.document_id)
            if document is None:
                current.ingest_status = "failed"
                current.ingest_error = "document missing"
                session.commit()
                continue
            product = (
                session.get(Product, document.product_id)
                if document.product_id is not None
                else None
            )
            try:
                inserted, status = ingest_version(
                    session, current, document, product, upload_dir, llm, judge
                )
            except Exception as exc:  # noqa: BLE001 - never leave a version stuck
                session.rollback()
                current = session.get(DocumentVersion, version_id)
                if current is not None:
                    current.ingest_status = "failed"
                    current.ingest_error = f"ingestion error: {exc}"
                    session.commit()
                continue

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
            (version.id for version in versions if version.ingest_status == "queued"),
            reverse=True,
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
