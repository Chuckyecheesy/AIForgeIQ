"""Review Center API — manual entry, human-only lifecycle actions, completeness.

Every mutation is deterministic and human-only; the actor guard rejects
agent/LLM actors before any state change (``specs/claim-lifecycle.md``,
``docs/decisions-log.md`` D-016).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.app import review
from backend.app.models import Product

router = APIRouter()


class ManualClaimRequest(BaseModel):
    product_id: int
    field_key: str
    value: Any = None
    evidence_scope: str = "unknown"
    evidence_id: int | None = None
    actor: str | None = None


class ActionRequest(BaseModel):
    actor: str | None = None
    reason: str | None = None
    value: Any = None


class ConflictResolutionRequest(BaseModel):
    approved_claim_id: int
    rejected_claim_ids: list[int] = Field(default_factory=list)
    operator_reason: str
    actor: str | None = None


def _error(exc: review.ReviewError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def _product_or_error(session, product_id: int):
    product = session.get(Product, product_id)
    if product is None:
        raise review.ReviewError(404, "product not found")
    return product


@router.post("/api/claims", status_code=201)
def create_manual_claim(request: Request, body: ManualClaimRequest):
    session = request.app.state.session_factory()
    try:
        product = _product_or_error(session, body.product_id)
        claim = review.manual_entry(
            session,
            product=product,
            field_key=body.field_key,
            value=body.value,
            evidence_scope=body.evidence_scope,
            evidence_id=body.evidence_id,
            actor=body.actor,
        )
        return JSONResponse(review.serialize_claim(session, claim), status_code=201)
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/approve")
def approve_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        actor = body.actor if body is not None else None
        claim = review.approve_claim(session, claim_id, actor=actor)
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/reject")
def reject_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        actor = body.actor if body is not None else None
        reason = body.reason if body is not None else None
        claim = review.reject_claim(session, claim_id, reason, actor=actor)
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/edit")
def edit_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        actor = body.actor if body is not None else None
        value = body.value if body is not None else None
        claim = review.edit_claim(session, claim_id, value, actor=actor)
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claim-conflicts/{conflict_id}/resolve")
def resolve_conflict(
    request: Request, conflict_id: int, body: ConflictResolutionRequest
):
    session = request.app.state.session_factory()
    try:
        conflict = review.resolve_conflict(
            session,
            conflict_id,
            approved_claim_id=body.approved_claim_id,
            rejected_claim_ids=body.rejected_claim_ids,
            operator_reason=body.operator_reason,
            actor=body.actor,
        )
        return JSONResponse(
            {
                "id": conflict.id,
                "product_id": conflict.product_id,
                "field_key": conflict.field_key,
                "claim_ids": conflict.claim_ids,
                "resolved_at": conflict.resolved_at.isoformat()
                if conflict.resolved_at
                else None,
                "resolution": conflict.resolution,
            }
        )
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.get("/api/products/{product_id}")
def product_summary(request: Request, product_id: int):
    session = request.app.state.session_factory()
    try:
        product = _product_or_error(session, product_id)
        summary = review.completeness_summary(session, product)
        return JSONResponse(
            {
                "id": product.id,
                "part_number": product.part_number,
                "customer_part_number": product.customer_part_number,
                "name": product.name,
                "public_id": product.public_id,
                **summary,
            }
        )
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.get("/api/products/{product_id}/passport")
def passport_preview(request: Request, product_id: int):
    session = request.app.state.session_factory()
    try:
        product = _product_or_error(session, product_id)
        preview = review.passport_preview(
            session, product, base_url=request.app.state.settings.public_base_url
        )
        return JSONResponse(preview)
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/products/{product_id}/passport/publish", status_code=201)
def publish_passport(request: Request, product_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        product = _product_or_error(session, product_id)
        actor = body.actor if body is not None else None
        row = review.publish_passport(
            session,
            product,
            actor=actor,
            base_url=request.app.state.settings.public_base_url,
        )
        return JSONResponse(
            {
                "version_no": row.version_no,
                "public_id": row.public_id,
                "published_at": row.published_at.isoformat()
                if row.published_at
                else None,
                "published_by": row.published_by,
                "payload": row.payload,
            },
            status_code=201,
        )
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()
