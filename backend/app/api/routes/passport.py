"""Public passport surface — the only two endpoints reachable without auth.

``GET /api/passport/{public_id}`` serves the latest published snapshot's
allow-listed payload; ``GET /api/passport/{public_id}/qr.png`` renders the QR for
the stable public URL (``specs/api-specification.md``). Neither endpoint ever
queries claims, evidence or documents directly (schema invariant 4).
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from backend.app.review import latest_passport, qr_png

router = APIRouter()


@router.get("/api/passport/{public_id}")
def public_passport(request: Request, public_id: str):
    session = request.app.state.session_factory()
    try:
        row = latest_passport(session, public_id)
        if row is None:
            return JSONResponse({"detail": "passport not found"}, status_code=404)
        return JSONResponse(row.payload or {})
    finally:
        session.close()


@router.get("/api/passport/{public_id}/qr.png")
def passport_qr(request: Request, public_id: str):
    session = request.app.state.session_factory()
    try:
        if latest_passport(session, public_id) is None:
            return JSONResponse({"detail": "passport not found"}, status_code=404)
        png = qr_png(request.app.state.settings.public_base_url, public_id)
        return Response(content=png, media_type="image/png")
    finally:
        session.close()
