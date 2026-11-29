"""POST /api/products/{id}/process — enqueue durable ingestion jobs (V1.2).

The request writes one ``processing_jobs`` row per queued version and returns;
the row, not the request, owns the work. The in-app consumer
(``JOBS_CONSUMER=true``, the default) or an out-of-process
``python -m backend.worker`` claims and runs it, so a restarted server resumes
what it was doing instead of losing the run.

The response and the polled contract are unchanged: ``200`` with
``{"queued_versions": [...]}``, and status on ``document_versions.ingest_status``
(queued → parsing → extracting → linking → complete, or failed/unparseable/
parked).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from sqlalchemy import select

from backend.app import tenancy
from backend.app.dispatch import dispatch_ingest
from backend.app.jobs import enqueue_ingest
from backend.app.models import Document, DocumentVersion
from backend.app.review import ReviewError

router = APIRouter()


@router.post("/api/products/{product_id}/process")
def process_product(request: Request, product_id: int = PathParam(...)):
    settings = request.app.state.settings
    session = request.app.state.session_factory()
    try:
        try:
            tenancy.product_for_write(
                session, tenancy.get_principal(request, session), product_id
            )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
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
        if not queued:
            return JSONResponse({"queued_versions": []})
        for version_id in queued:
            enqueue_ingest(
                session, version_id, max_attempts=settings.jobs_max_attempts
            )
    finally:
        session.close()

    # The rows are committed: on Lambda the API holds no consumer, so nudge the
    # ingest function. ``in_app`` means a consumer in this process owns them, and
    # ``failed`` means they will sit queued until the next nudge (D-087).
    dispatch = dispatch_ingest(settings)
    return JSONResponse(
        {"queued_versions": queued, "dispatch": dispatch}, status_code=200
    )
