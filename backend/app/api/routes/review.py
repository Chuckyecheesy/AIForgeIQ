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
from sqlalchemy import select

from backend.app import review, tenancy
from backend.app.models import ClaimConflict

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
    human_name: str | None = None
    # Edit may amend the value, its applicability scope and its citations in
    # one human act (a manual claim, or a passage found by hand).
    evidence_ids: list[int] = Field(default_factory=list)
    evidence_scope: str | None = None


class EvidenceAssessmentRequest(BaseModel):
    assessment: str
    reason: str | None = None
    actor: str | None = None


class ConflictResolutionRequest(BaseModel):
    approved_claim_id: int
    rejected_claim_ids: list[int] = Field(default_factory=list)
    operator_reason: str
    actor: str | None = None


def _error(exc: review.ReviewError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def _product_or_error(request, session, product_id: int):
    """Product lookup scoped to the caller's tenant (404 when it is not theirs)."""
    principal = tenancy.get_principal(request, session)
    return tenancy.owned_product(session, principal, product_id)


@router.post("/api/claims", status_code=201)
def create_manual_claim(request: Request, body: ManualClaimRequest):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        product = tenancy.owned_product(session, principal, body.product_id)
        if body.evidence_id is not None:
            tenancy.owned_evidence(session, principal, body.evidence_id)
        claim = review.manual_entry(
            session,
            product=product,
            field_key=body.field_key,
            value=body.value,
            evidence_scope=body.evidence_scope,
            evidence_id=body.evidence_id,
            actor=tenancy.actor_for(principal, body.actor),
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
        principal = tenancy.get_principal(request, session)
        human_name = body.human_name if body is not None else None
        tenancy.claim_for_write(session, principal, claim_id)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        claim = review.approve_claim(session, claim_id, actor=actor, human_name=human_name)
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/reject")
def reject_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        reason = body.reason if body is not None else None
        human_name = body.human_name if body is not None else None
        tenancy.claim_for_write(session, principal, claim_id)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        claim = review.reject_claim(
            session, claim_id, reason, actor=actor, human_name=human_name
        )
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/edit")
def edit_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        value = body.value if body is not None else None
        human_name = body.human_name if body is not None else None
        evidence_ids = body.evidence_ids if body is not None else []
        evidence_scope = body.evidence_scope if body is not None else None
        principal = tenancy.get_principal(request, session)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        tenancy.claim_for_write(session, principal, claim_id)
        # A citation must point into the caller's own corpus.
        tenancy.require_owned_evidence(session, principal, evidence_ids)
        claim = review.edit_claim(
            session,
            claim_id,
            value,
            actor=actor,
            human_name=human_name,
            evidence_ids=evidence_ids,
            evidence_scope=evidence_scope,
        )
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/override")
def override_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        value = body.value if body is not None else None
        human_name = body.human_name if body is not None else None
        reason = body.reason if body is not None else None
        principal = tenancy.get_principal(request, session)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        tenancy.claim_for_write(session, principal, claim_id)
        claim = review.override_claim(
            session, claim_id, value, actor=actor, human_name=human_name, reason=reason
        )
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/request-evidence")
def request_evidence(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        reason = body.reason if body is not None else None
        human_name = body.human_name if body is not None else None
        principal = tenancy.get_principal(request, session)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        tenancy.claim_for_write(session, principal, claim_id)
        claim = review.request_evidence(
            session, claim_id, reason, actor=actor, human_name=human_name
        )
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/defer")
def defer_claim(request: Request, claim_id: int, body: ActionRequest | None = None):
    session = request.app.state.session_factory()
    try:
        reason = body.reason if body is not None else None
        human_name = body.human_name if body is not None else None
        principal = tenancy.get_principal(request, session)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
        tenancy.claim_for_write(session, principal, claim_id)
        claim = review.defer_claim(
            session, claim_id, reason, actor=actor, human_name=human_name
        )
        return JSONResponse(review.serialize_claim(session, claim))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/claims/{claim_id}/evidence/{evidence_id}/assessment")
def assess_claim_evidence(
    request: Request,
    claim_id: int,
    evidence_id: int,
    body: EvidenceAssessmentRequest,
):
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.claim_for_write(session, principal, claim_id)
        tenancy.owned_evidence(session, principal, evidence_id)
        link, claim = review.assess_claim_evidence(
            session,
            claim_id,
            evidence_id,
            assessment=body.assessment,
            reason=body.reason,
            actor=tenancy.actor_for(principal, body.actor),
        )
        return JSONResponse(
            {
                "claim_id": claim.id,
                "evidence_id": link.evidence_id,
                "assessment": link.assessment,
                "assessed_by": link.assessed_by,
                "claim_status": claim.status,
            }
        )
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
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        tenancy.owned_conflict(session, principal, conflict_id)
        conflict = review.resolve_conflict(
            session,
            conflict_id,
            approved_claim_id=body.approved_claim_id,
            rejected_claim_ids=body.rejected_claim_ids,
            operator_reason=body.operator_reason,
            actor=tenancy.actor_for(principal, body.actor),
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


@router.get("/api/claim-conflicts")
def list_claim_conflicts(request: Request, product_id: int | None = None):
    """Open conflict groups for the review surface (D-026).

    Read-only: rows are opened by deterministic ingestion validation, and
    resolving one stays the human conflict action.
    """
    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = select(ClaimConflict).where(ClaimConflict.resolved_at.is_(None))
        if product_id is not None:
            tenancy.owned_product(session, principal, product_id)
            statement = statement.where(ClaimConflict.product_id == product_id)
        elif principal.scoped:
            statement = statement.where(
                ClaimConflict.product_id.in_(tenancy.product_ids_for(principal))
            )
        rows = session.scalars(statement.order_by(ClaimConflict.id)).all()
        return {
            "claim_conflicts": [
                {
                    "id": row.id,
                    "product_id": row.product_id,
                    "field_key": row.field_key,
                    "claim_ids": [int(item) for item in (row.claim_ids or [])],
                    "detected_at": row.detected_at.isoformat() if row.detected_at else None,
                }
                for row in rows
            ]
        }
    finally:
        session.close()


@router.get("/api/approval-records")
def list_approval_records(request: Request, product_id: int | None = None):
    from backend.app.models import ApprovalRecord

    session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = select(ApprovalRecord)
        if product_id is not None:
            tenancy.owned_product(session, principal, product_id)
            statement = statement.where(ApprovalRecord.product_id == product_id)
        elif principal.scoped:
            statement = statement.where(
                ApprovalRecord.product_id.in_(tenancy.product_ids_for(principal))
            )
        rows = session.scalars(statement.order_by(ApprovalRecord.id)).all()
        return {
            "approval_records": [
                {
                    "id": row.id,
                    "product_id": row.product_id,
                    "activity": row.activity,
                    "actor": row.actor,
                    "human_name": row.human_name,
                    "decision": row.decision,
                    "previous_value": row.previous_value,
                    "proposed_value": row.proposed_value,
                    "final_value": row.final_value,
                    "reason": row.reason,
                    "evidence_ids": row.evidence_ids,
                    "calculation_ids": row.calculation_ids,
                    "claim_id": row.claim_id,
                    "reconciliation_assessment_id": row.reconciliation_assessment_id,
                    "at": row.at.isoformat() if row.at else None,
                }
                for row in rows
            ]
        }
    finally:
        session.close()


@router.post("/api/products/{product_id}/recalculate")
def recalculate(request: Request, product_id: int):
    from backend.app.calculations import recalculate_product, serialize_calculation

    session = request.app.state.session_factory()
    try:
        product = tenancy.product_for_write(
            session, tenancy.get_principal(request, session), product_id
        )
        created = recalculate_product(session, product.id)
        session.commit()
        return {
            "calculations": [serialize_calculation(session, row) for row in created]
        }
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.get("/api/products/{product_id}")
def product_summary(request: Request, product_id: int):
    session = request.app.state.session_factory()
    try:
        product = _product_or_error(request, session, product_id)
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
        product = _product_or_error(request, session, product_id)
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
        principal = tenancy.get_principal(request, session)
        product = tenancy.product_for_publish(session, principal, product_id)
        actor = tenancy.actor_for(principal, body.actor if body is not None else None)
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
