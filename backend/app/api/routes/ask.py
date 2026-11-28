"""``POST /api/ask`` — internal grounded-answer endpoint (R16).

The service in ``backend/app/answer.py`` owns retrieval, context selection and
the citation guard; this route is a thin adapter. It is internal-operator only:
it lives under ``/api`` and is never reachable from the public passport space.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.app.answer import AskError, answer_question

router = APIRouter()


class AskRequest(BaseModel):
    product_id: int
    question: str = ""
    doc_type: str | None = None
    top_k: int = 20


@router.post("/api/ask")
def ask(request: Request, body: AskRequest):
    session = request.app.state.session_factory()
    try:
        payload = answer_question(
            session,
            product_id=body.product_id,
            question=body.question,
            provider=request.app.state.llm_provider,
            judge=request.app.state.judge,
            settings=request.app.state.settings,
            bm25_index=request.app.state.bm25_index,
            vector_index=request.app.state.vector_index,
            doc_type=body.doc_type,
            top_k=body.top_k,
        )
        return JSONResponse(payload)
    except AskError as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    finally:
        session.close()
