"""GET /api/search — Standard RAG hybrid retrieval endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend.app.retrieval.indexing import BM25Index
from backend.app.retrieval.pipeline import search
from backend.app.retrieval.rerank import StandardReranker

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
        bm25_index: BM25Index = request.app.state.bm25_index
        vector_index = request.app.state.vector_index
        results = search(
            q,
            bm25_index=bm25_index,
            vector_index=vector_index,
            db=db,
            product_id=product_id,
            doc_type=doc_type,
            top_k=top_k,
            reranker=_reranker,
        )
    finally:
        db.close()
    return JSONResponse({"results": results})
