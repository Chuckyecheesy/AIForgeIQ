"""External web research endpoints (internal operator surface).

``POST /api/research`` runs one bounded research query through
``WebResearchService`` and acquires the returned pages as evidence.
``GET /api/research`` lists past runs (including degraded/failed ones).

Never public: research sources are internal evidence for a human reviewer, and
no endpoint here creates, approves or publishes a claim.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import review, tenancy
from backend.app.models import Product, ResearchRun
from backend.app.research.claims import create_claim_from_source
from backend.app.research.service import TOPICS, WebResearchService, build_index_units
from backend.app.review import ReviewError

router = APIRouter()


class ResearchClaimRequest(BaseModel):
    field_key: str
    value: Any = None
    unit: str | None = None
    evidence_scope: str = "unknown"
    product_id: int | None = None
    actor: str | None = None


class ResearchRequest(BaseModel):
    query: str
    product_id: int | None = None
    topic: str = "other"
    max_results: int | None = None
    # Pin the backend for this run (any slug from GET /api/research "backends");
    # omitted = WEB_RESEARCH_PROVIDER, whose default "auto" may rotate between
    # keyless backends and therefore records whichever one answered.
    provider: str | None = None


def _iso(value):
    return value.isoformat() if value is not None else None


def _run_payload(run: ResearchRun) -> dict:
    return {
        "id": run.id,
        "product_id": run.product_id,
        "query": run.query,
        "topic": run.topic,
        "profile": run.profile,
        "provider": run.provider,
        "requested_provider": run.requested_provider,
        "status": run.status,
        "result_count": run.result_count,
        "created_documents": run.created_documents,
        "document_version_ids": run.document_version_ids or [],
        "error": run.error,
        "created_at": _iso(run.created_at),
    }


def _index_new_evidence(
    request: Request, db: Session, sources: list[dict], product_id: int | None = None
) -> None:
    """Index acquired pages for Standard RAG (same shape as ingested evidence)."""
    new_ids: list[int] = []
    for source in sources:
        if source.get("reused"):
            continue
        new_ids.extend(int(item) for item in source.get("evidence_ids", []))
    units = build_index_units(db, new_ids)
    if not units:
        return
    manufacturer_id = None
    if product_id is not None:
        product = db.get(Product, int(product_id))
        manufacturer_id = product.manufacturer_id if product is not None else None
    with request.app.state.retrieval_lock:
        request.app.state.bm25_index.add(units)
        request.app.state.vector_index.add(units)
        if manufacturer_id is not None:
            # The tenant's own collection, not the shared one (D-077).
            request.app.state.vector_index.for_tenant(int(manufacturer_id)).add(units)
            tenancy.tenant_index_for_units(
                request.app, int(manufacturer_id), units
            )


@router.post("/api/research")
def run_research(request: Request, payload: ResearchRequest):
    # A run acquires documents, so it belongs to one tenant's product: a foreign
    # product is 404 and a scoped caller must name one rather than create an
    # unowned document.
    guard = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, guard)
        try:
            tenancy.require_write(principal)
            if payload.product_id is not None:
                tenancy.owned_product(guard, principal, payload.product_id)
            elif principal.scoped:
                return JSONResponse(
                    {"detail": "product_id is required: research output belongs to a product"},
                    status_code=400,
                )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    finally:
        guard.close()
    service: WebResearchService = request.app.state.web_research
    settings = request.app.state.settings
    provider = (
        payload.provider or settings.web_research_provider or "auto"
    ).strip().lower()
    allowed = set(service.backends)
    # "auto" is WebRouter's own order, not a pin: it is always a valid request
    # (and the only route to the keyless tiers). A *named* backend must be one
    # this deployment can serve on both legs — under the off profile the set is
    # empty, so every named pin is refused here instead of being written into an
    # audit row as a provider that cannot exist (D-047).
    if provider != "auto" and provider not in allowed:
        detail = (
            f"unsupported research provider '{provider}'; choose one of {sorted(allowed)}"
            if allowed
            else (
                f"unsupported research provider '{provider}'; web research is off "
                "(WEB_RESEARCH_PROFILE=off), so no backend can be pinned"
            )
        )
        return JSONResponse({"detail": detail}, status_code=400)
    db: Session = request.app.state.session_factory()
    try:
        try:
            result = service.run(
                db,
                query=payload.query,
                product_id=payload.product_id,
                topic=payload.topic,
                max_results=payload.max_results,
                provider=provider,
            )
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=400)
        _index_new_evidence(
            request, db, result.get("sources", []), product_id=payload.product_id
        )
        return JSONResponse(result)
    finally:
        db.close()


@router.post("/api/research/sources/{evidence_id}/claims", status_code=201)
def create_claim_from_research_source(
    request: Request, evidence_id: int, body: ResearchClaimRequest
):
    """One-click claim: cite this external source as the claim's evidence.

    The claim lands as ``needs_review`` through the deterministic manual-entry
    path; approval stays human-only and the publish gate separately refuses a
    block carried only by external research.
    """
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        try:
            tenancy.require_write(principal)
            tenancy.owned_evidence(session, principal, evidence_id)
            if body.product_id is not None:
                tenancy.owned_product(session, principal, body.product_id)
            elif principal.scoped:
                return JSONResponse(
                    {"detail": "product_id is required: a claim belongs to a product"},
                    status_code=400,
                )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        claim = create_claim_from_source(
            session,
            evidence_id,
            field_key=body.field_key,
            value=body.value,
            unit=body.unit,
            evidence_scope=body.evidence_scope,
            product_id=body.product_id,
            actor=tenancy.actor_for(principal, body.actor),
        )
        return JSONResponse(review.serialize_claim(session, claim), status_code=201)
    except review.ReviewError as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    finally:
        session.close()


@router.get("/api/research")
def list_research_runs(
    request: Request,
    product_id: int | None = Query(default=None),
    topic: str | None = Query(default=None),
):
    db: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, db)
        statement = select(ResearchRun).order_by(ResearchRun.id.desc())
        if product_id is not None:
            try:
                tenancy.owned_product(db, principal, product_id)
            except ReviewError as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            statement = statement.where(ResearchRun.product_id == product_id)
        elif principal.scoped:
            statement = statement.where(
                ResearchRun.product_id.in_(tenancy.product_ids_for(principal))
            )
        if topic is not None:
            statement = statement.where(ResearchRun.topic == topic)
        runs = db.scalars(statement).all()
        return JSONResponse(
            {
                "runs": [_run_payload(run) for run in runs],
                "topics": list(TOPICS),
                # The *active* profile, not the configured one: a webrouter
                # deployment whose package is missing runs on the off provider,
                # and the panel must not claim a live profile that is not live
                # (D-047). ``run.profile`` already reports the same value.
                "profile": getattr(
                    request.app.state.web_research.provider,
                    "name",
                    request.app.state.settings.web_research_profile,
                ),
                "provider": request.app.state.settings.web_research_provider,
                "backends": list(request.app.state.web_research.backends),
                "fields": sorted(review.FIELD_BLOCKS),
                "scopes": list(review.SCOPES),
            }
        )
    finally:
        db.close()
