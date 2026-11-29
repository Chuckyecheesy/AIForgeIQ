"""The work behind one ingestion job (V1.2).

This is the pipeline that used to run inside the request-triggered thread: parse,
classify, extract, link, index, and only then flip the version to ``complete``
so a poller never observes an evidence-complete version that is not searchable.

``process_version`` returns the resulting ``ingest_status``. A terminal status
means the job did its work (including ``parked``/``unparseable``, which are
outcomes rather than failures); a non-terminal one means the run stopped short
and the consumer should retry. ``"missing"`` means the row the job names no
longer exists and retrying cannot help.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import tenancy
from backend.app.ingestion.pipeline import TERMINAL_STATUSES, ingest_version
from backend.app.models import Document, DocumentVersion, Evidence, Product

MISSING = "missing"


def load_units_for_indexing(engine, version_id: int) -> list[dict]:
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


def process_version(app, version_id: int) -> str:
    """Ingest and index one queued version; returns its resulting status."""
    engine = app.state.engine
    upload_dir = app.state.upload_dir
    lock = app.state.retrieval_lock
    bm25_index = app.state.bm25_index
    vector_index = app.state.vector_index
    llm = app.state.llm_provider
    judge = app.state.judge

    with Session(engine) as session:
        current = session.get(DocumentVersion, version_id)
        if current is None:
            return MISSING
        if current.ingest_status in TERMINAL_STATUSES:
            return current.ingest_status
        document = session.get(Document, current.document_id)
        if document is None:
            current.ingest_status = "failed"
            current.ingest_error = "document missing"
            session.commit()
            return "failed"
        product = (
            session.get(Product, document.product_id)
            if document.product_id is not None
            else None
        )
        # Exceptions propagate: the consumer counts the attempt and decides
        # whether to retry or to mark the version failed.
        inserted, status = ingest_version(
            session, current, document, product, upload_dir, llm, judge
        )

    if status != "linking" or inserted <= 0:
        return status

    new_units = load_units_for_indexing(engine, version_id)
    with lock:
        bm25_index.add(new_units)
        vector_index.add(new_units)
        if product is not None:
            # Keep the tenant's own indexes current; a fresh upload must be
            # searchable by the tenant without a restart, and the tenant's
            # vectors live in its own collection (D-077).
            tenant_id = int(product.manufacturer_id)
            vector_index.for_tenant(tenant_id).add(new_units)
            tenancy.tenant_index_for_units(app, tenant_id, new_units)

    with Session(engine) as session:
        current = session.get(DocumentVersion, version_id)
        if current is not None:
            current.ingest_status = "complete"
            current.ingest_error = None
            session.commit()
    return "complete"
