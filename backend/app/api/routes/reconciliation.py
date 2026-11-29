"""Reconciliation API (internal operator surface, read-only).

Lists the deterministic new-claim-vs-existing assessments. The human decision
over an assessment is recorded through the approval endpoints; nothing here
mutates claims.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from backend.app import tenancy
from backend.app.models import ReconciliationAssessment
from backend.app.reconciliation import serialize_assessment
from backend.app.review import ReviewError

router = APIRouter()


@router.get("/api/reconciliation-assessments")
def list_assessments(request: Request, product_id: int | None = None):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = select(ReconciliationAssessment)
        if product_id is not None:
            try:
                tenancy.owned_product(session, principal, product_id)
            except ReviewError as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            statement = statement.where(
                ReconciliationAssessment.product_id == product_id
            )
        elif principal.scoped:
            statement = statement.where(
                ReconciliationAssessment.product_id.in_(
                    tenancy.product_ids_for(principal)
                )
            )
        rows = session.scalars(
            statement.order_by(ReconciliationAssessment.id)
        ).all()
        return {
            "reconciliation_assessments": [
                serialize_assessment(row) for row in rows
            ]
        }
    finally:
        session.close()


@router.get("/api/reconciliation-assessments/{assessment_id}")
def get_assessment(request: Request, assessment_id: int):
    session = request.app.state.session_factory()
    try:
        try:
            row = tenancy.owned_assessment(
                session, tenancy.get_principal(request, session), assessment_id
            )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return JSONResponse(serialize_assessment(row))
    finally:
        session.close()