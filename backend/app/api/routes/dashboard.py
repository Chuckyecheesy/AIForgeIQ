"""``GET /api/dashboard`` — operator landing summary (``specs/api-specification.md``).

A convenience composition of surfaces the workspace already renders one by one:
per-product completeness/publish gate, processing activity counted from document
versions, open conflicts, and the provider profiles that are **actually active**.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import review, tenancy
from backend.app.answer import provider_status
from backend.app.models import Document, DocumentVersion, Product

router = APIRouter()

TERMINAL_INGEST = {"complete", "failed", "unparseable", "parked"}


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
        principal = tenancy.get_principal(request, session)
        product_statement = select(Product).order_by(Product.id)
        document_statement = select(Document).order_by(Document.id)
        version_statement = select(DocumentVersion)
        if principal.scoped:
            product_statement = product_statement.where(
                Product.manufacturer_id == int(principal.tenant_id)
            )
            document_statement = document_statement.where(
                Document.product_id.in_(tenancy.product_ids_for(principal))
            )
            version_statement = version_statement.join(
                Document, DocumentVersion.document_id == Document.id
            ).where(Document.product_id.in_(tenancy.product_ids_for(principal)))
        products = session.scalars(product_statement).all()
        payloads = [_product_payload(session, product) for product in products]

        documents = session.scalars(document_statement).all()
        versions = session.scalars(version_statement).all()

        by_status: dict[str, int] = {}
        for version in versions:
            status = version.ingest_status or "queued"
            by_status[status] = by_status.get(status, 0) + 1

        # Counts only: the per-version rows (with failures and park reasons) come
        # from GET /api/documents, which the strip already polls.
        processing = {
            "documents": len(documents),
            "versions": len(versions),
            "pending_versions": sum(
                1
                for version in versions
                if (version.ingest_status or "queued") not in TERMINAL_INGEST
            ),
            "by_status": dict(sorted(by_status.items())),
        }

        status = provider_status(request.app.state.llm_provider, request.app.state.judge)
        status["warnings"] = []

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
