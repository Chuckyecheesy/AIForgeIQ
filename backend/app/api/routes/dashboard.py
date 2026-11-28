"""``GET /api/dashboard`` — operator landing summary (``specs/api-specification.md``).

A convenience composition of surfaces the workspace already renders one by one:
per-product completeness/publish gate, processing activity counted from document
versions, open conflicts, and the provider profiles that are **actually active**.

The last part is the point. ``provider_status`` reports what answered, not what
was requested: Jev is never constructed while its contract is unverified, so a
requested ``JEV_PROFILE=jev`` is reported as the rule fallback *with a warning*
rather than a profile that is silently not in effect (D-010, D-013).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import review
from backend.app.answer import provider_status
from backend.app.models import Document, DocumentVersion, Product

router = APIRouter()

TERMINAL_INGEST = {"complete", "failed", "unparseable", "parked"}

JEV_FALLBACK_WARNING = (
    "JEV_PROFILE=jev requested, but the Jev contract is unverified: the deterministic "
    "RuleGrader is active and no Jev client was constructed."
)


def _product_payload(session: Session, product: Product) -> dict:
    return {
        "id": product.id,
        "part_number": product.part_number,
        "customer_part_number": product.customer_part_number,
        "name": product.name,
        "public_id": product.public_id,
        **review.completeness_summary(session, product),
    }


@router.get("/api/dashboard")
def dashboard(request: Request):
    session: Session = request.app.state.session_factory()
    try:
        products = session.scalars(select(Product).order_by(Product.id)).all()
        payloads = [_product_payload(session, product) for product in products]

        documents = session.scalars(select(Document).order_by(Document.id)).all()
        versions = session.scalars(select(DocumentVersion)).all()

        by_status: dict[str, int] = {}
        for version in versions:
            status = version.ingest_status or "queued"
            by_status[status] = by_status.get(status, 0) + 1

        processing = {
            "documents": len(documents),
            "versions": len(versions),
            "pending_versions": sum(
                1
                for version in versions
                if (version.ingest_status or "queued") not in TERMINAL_INGEST
            ),
            "by_status": dict(sorted(by_status.items())),
            "failed": [
                {
                    "version_id": version.id,
                    "document_id": version.document_id,
                    "error": version.ingest_error,
                }
                for version in versions
                if version.ingest_status == "failed"
            ],
            "parked": [
                {
                    "document_id": document.id,
                    "title": document.title,
                    "reason": document.parked_reason,
                }
                for document in documents
                if document.parked_reason
            ],
        }

        status = provider_status(request.app.state.llm_provider, request.app.state.judge)
        warnings: list[str] = []
        if getattr(request.app.state.settings, "jev_profile", "rule") == "jev":
            warnings.append(JEV_FALLBACK_WARNING)
        status["warnings"] = warnings

        return JSONResponse(
            {
                "products": payloads,
                "processing": processing,
                "open_conflicts": sum(int(item.get("open_conflicts", 0)) for item in payloads),
                "unpublishable_blocks": sorted(
                    {
                        block
                        for item in payloads
                        for block in item["publish_gate"]["blocking_blocks"]
                    }
                ),
                "provider_status": status,
            }
        )
    finally:
        session.close()
