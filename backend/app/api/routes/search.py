"""GET /api/search — Standard RAG hybrid retrieval endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend.app import tenancy
from backend.app.retrieval.pipeline import search
from backend.app.retrieval.rerank import StandardReranker
from backend.app.review import ReviewError

router = APIRouter()

_reranker = StandardReranker()


@router.get("/api/search")
def search_endpoint(
    request: Request,
    q: str = Query(default=""),
    product_id: int | None = Query(default=None),
    doc_type: str | None = Query(default=None),
    top_k: int = Query(default=20),
):
    db: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, db)
        if product_id is not None:
            try:
                tenancy.owned_product(db, principal, product_id)
            except ReviewError as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        results = search(
            q,
            bm25_index=tenancy.bm25_for(request.app, principal, db),
            vector_index=request.app.state.vector_index,
            db=db,
            product_id=product_id,
            doc_type=doc_type,
            top_k=top_k,
            reranker=_reranker,
            allowed_evidence_ids=tenancy.evidence_ids_for(db, principal),
            tenant_id=principal.tenant_id if principal.scoped else None,
        )
    finally:
        db.close()
    return JSONResponse({"results": results})
