"""Calculation API (internal operator surface).

Read-only listing plus a human-only approve for provisional/conflict results.
Arithmetic is always deterministic (``backend/app/calculations.py``); no endpoint
computes a value from an LLM.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select

from backend.app import calculations, tenancy
from backend.app.models import Calculation
from backend.app.review import ReviewError

router = APIRouter()


class ApproveCalculationRequest(BaseModel):
    actor: str | None = None
    human_name: str | None = None


def _error(exc) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


@router.get("/api/calculations")
def list_calculations(request: Request, product_id: int | None = None):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = select(Calculation)
        if product_id is not None:
            try:
                tenancy.owned_product(session, principal, product_id)
            except ReviewError as exc:
                return _error(exc)
            statement = statement.where(Calculation.product_id == product_id)
        elif principal.scoped:
            statement = statement.where(
                Calculation.product_id.in_(tenancy.product_ids_for(principal))
            )
        rows = session.scalars(statement.order_by(Calculation.id)).all()
        return {
            "calculations": [
                calculations.serialize_calculation(session, row) for row in rows
            ]
        }
    finally:
        session.close()


@router.get("/api/calculations/{calculation_id}")
def get_calculation(request: Request, calculation_id: int):
    session = request.app.state.session_factory()
    try:
        try:
            row = tenancy.owned_calculation(
                session, tenancy.get_principal(request, session), calculation_id
            )
        except ReviewError as exc:
            return _error(exc)
        return JSONResponse(calculations.serialize_calculation(session, row))
    finally:
        session.close()


@router.post("/api/calculations/{calculation_id}/approve")
def approve_calculation(request: Request, calculation_id: int, body: ApproveCalculationRequest | None = None):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        try:
            tenancy.require_write(principal)
            tenancy.owned_calculation(session, principal, calculation_id)
        except ReviewError as exc:
            return _error(exc)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        row = calculations.approve_calculation(session, calculation_id, actor=actor)
        return JSONResponse(calculations.serialize_calculation(session, row))
    except calculations.CalculationError as exc:
        return _error(exc)
    finally:
        session.close()