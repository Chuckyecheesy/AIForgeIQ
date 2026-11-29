"""Change-event surface: reads plus the two human-triggered actions (D-044).

Version pairing happens in ``POST /api/documents/upload``. ``…/investigate`` runs
the bounded read-only agent loop and persists ``agent_runs`` + the impact report;
``…/apply`` is the deterministic service that moves affected verified claims to
``needs_review``. They are separate calls on purpose: one request that let agent
output mutate claim state would erase the boundary AT-016 guards.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import change_detection, review, tenancy
from backend.app.agent.execution import interrupt_investigation, runs_for_event
from backend.app.agent.graph import run_investigation
from backend.app.change_impact import ChangeImpactError, apply_impact_report
from backend.app.jobs import claim_agent_job, complete_job, fail_job
from backend.app.models import AgentRun, ChangeEvent, Document, DocumentVersion

router = APIRouter()


class CreateChangeEventRequest(BaseModel):
    product_id: int
    field_key: str
    claim_ids: list[int]
    actor: str | None = None


class ResolveChangeEventRequest(BaseModel):
    reason: str | None = None
    actor: str | None = None


def utcnow() -> datetime:
    return datetime.now(UTC)


def _error(exc: review.ReviewError) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


def _iso(value):
    return value.isoformat() if value is not None else None


def _agent_run_payload(run: AgentRun) -> dict:
    """One investigation attempt with the trace it retained, partial runs included."""
    return {
        "id": int(run.id),
        "change_event_id": int(run.change_event_id),
        "created_at": _iso(run.created_at),
        "finished_at": _iso(run.finished_at),
        "iterations_used": run.iterations_used,
        "llm_profile": run.llm_profile,
        "outcome": run.outcome,
        "error": run.error,
        "iterations": [
            {
                "iteration": entry.get("iteration"),
                "tool": entry.get("tool"),
                "input": entry.get("input"),
                "output": entry.get("output"),
                "planner": entry.get("planner"),
            }
            for entry in (run.trace or [])
            if isinstance(entry, dict)
        ],
    }


def _agent_run_summary(run: AgentRun) -> dict:
    return {
        key: value
        for key, value in _agent_run_payload(run).items()
        if key != "iterations"
    }


def _version_no(session: Session, version_id: int | None) -> int | None:
    """The document's version number — the id in ``…_version_id`` is a row id."""
    if version_id is None:
        return None
    version = session.get(DocumentVersion, int(version_id))
    return version.version_no if version is not None else None


def _source_documents(session: Session, event: ChangeEvent) -> list[dict]:
    """Both documents of a cross-document event; one for a revision."""
    version_ids = [
        version_id
        for version_id in (event.old_version_id, event.new_version_id)
        if version_id is not None
    ]
    documents: list[dict] = []
    for version_id in version_ids:
        version = session.get(DocumentVersion, int(version_id))
        if version is None:
            continue
        document = session.get(Document, version.document_id)
        documents.append(
            {
                "document_id": int(version.document_id),
                "version_id": int(version.id),
                "version_no": version.version_no,
                "title": document.title if document is not None else None,
            }
        )
    return documents


def _event_payload(session: Session, event: ChangeEvent) -> dict:
    document = session.get(Document, event.document_id)
    run = session.get(AgentRun, event.agent_run_id) if event.agent_run_id else None
    return {
        "id": event.id,
        "kind": event.kind or "revision",
        "field_key": event.field_key,
        "recency": event.recency,
        "resolution": event.resolution,
        "document_id": event.document_id,
        "document_title": document.title if document is not None else None,
        "product_id": document.product_id if document is not None else None,
        "source_documents": _source_documents(session, event),
        "old_version_id": event.old_version_id,
        "new_version_id": event.new_version_id,
        "old_version_no": _version_no(session, event.old_version_id),
        "new_version_no": _version_no(session, event.new_version_id),
        "detected_at": _iso(event.detected_at),
        "status": event.status,
        "resolved_at": _iso(event.resolved_at),
        "affected_claim_ids": event.affected_claim_ids or [],
        "impact_report": event.impact_report,
        "agent_run": (
            {
                "id": run.id,
                "iterations_used": run.iterations_used,
                "outcome": run.outcome,
                "llm_profile": run.llm_profile,
                "finished_at": _iso(run.finished_at),
                "error": run.error,
                "iterations": [
                    {
                        "iteration": entry.get("iteration"),
                        "tool": entry.get("tool"),
                        "output": entry.get("output"),
                    }
                    for entry in (run.trace or [])
                    if isinstance(entry, dict)
                ],
            }
            if run is not None
            else None
        ),
        # Every attempt for the event, newest first: an interrupted run keeps the
        # trace it checkpointed, so a crash is inspectable rather than invisible.
        "agent_runs": [
            _agent_run_summary(item) for item in runs_for_event(session, event.id)
        ],
    }


@router.get("/api/change-events")
def list_change_events(
    request: Request, product_id: int | None = Query(default=None)
):
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = select(ChangeEvent).order_by(ChangeEvent.id)
        if product_id is not None:
            try:
                tenancy.owned_product(session, principal, product_id)
            except review.ReviewError as exc:
                return _error(exc)
            statement = statement.join(
                Document, ChangeEvent.document_id == Document.id
            ).where(Document.product_id == int(product_id))
        elif principal.scoped:
            statement = statement.join(
                Document, ChangeEvent.document_id == Document.id
            ).where(Document.product_id.in_(tenancy.product_ids_for(principal)))
        events = session.scalars(statement).all()
        return {"change_events": [_event_payload(session, event) for event in events]}
    finally:
        session.close()


@router.get("/api/change-events/{change_event_id}")
def change_event_detail(request: Request, change_event_id: int):
    session: Session = request.app.state.session_factory()
    try:
        try:
            event = tenancy.owned_change_event(
                session, tenancy.get_principal(request, session), change_event_id
            )
        except review.ReviewError as exc:
            return _error(exc)
        return _event_payload(session, event)
    finally:
        session.close()


@router.post("/api/change-events", status_code=201)
def create_change_event(request: Request, body: CreateChangeEventRequest):
    """Record two different documents disagreeing about one field (D-048).

    Human-only: the ordering is deterministic, and nothing is investigated,
    verified or published by this call.
    """
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        tenancy.owned_product(session, principal, body.product_id)
        review.ensure_human_actor(tenancy.actor_for(principal, body.actor))
        try:
            event = change_detection.open_cross_document_event(
                session,
                product_id=int(body.product_id),
                field_key=body.field_key,
                claim_ids=body.claim_ids,
            )
        except change_detection.CrossDocumentError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=400)
        return JSONResponse(
            {
                "change_event_id": int(event.id),
                "kind": event.kind,
                "recency": event.recency,
            },
            status_code=201,
        )
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.post("/api/change-events/{change_event_id}/resolve")
def resolve_change_event(
    request: Request, change_event_id: int, body: ResolveChangeEventRequest | None = None
):
    """Close a report with no flip target by acknowledging the contradiction.

    The reachable end state for ``recency.basis="none"``: it needs no
    ``claim_conflicts`` row, because the change layer never guarantees one.
    """
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        operator = review.ensure_human_actor(
            tenancy.actor_for(principal, body.actor if body is not None else None)
        )
        reason = (body.reason if body is not None else None) or ""
        # Ownership before validation: another tenant's event answers 404 whatever
        # the request body says.
        event = tenancy.owned_change_event(session, principal, change_event_id)
        if not reason.strip():
            return JSONResponse(
                {"detail": "acknowledging a contradiction requires a reason"}, status_code=400
            )
        if event.status != "report_ready":
            return JSONResponse(
                {
                    "detail": (
                        f"change event is {event.status}; only a report_ready event "
                        "can be acknowledged"
                    )
                },
                status_code=409,
            )
        if (event.kind or "revision") != "cross_document":
            return JSONResponse(
                {
                    "detail": (
                        "only a cross-document event can be acknowledged; a revision "
                        "is resolved by deciding its claims"
                    )
                },
                status_code=409,
            )
        basis = (event.recency or {}).get("basis")
        if basis != "none":
            return JSONResponse(
                {
                    "detail": (
                        f"the event has a deterministic ordering (basis={basis!r}); only an "
                        "unordered contradiction can be acknowledged"
                    )
                },
                status_code=409,
            )
        if event.affected_claim_ids:
            return JSONResponse(
                {
                    "detail": (
                        "the event has affected claims to decide; approve or reject them "
                        "instead of acknowledging it"
                    )
                },
                status_code=409,
            )
        event.status = "resolved"
        event.resolved_at = utcnow()
        event.resolution = {
            "outcome": "contradiction_acknowledged",
            "basis": (event.recency or {}).get("basis"),
            "reason": reason.strip(),
            "actor": operator,
        }
        session.commit()
        return JSONResponse(_event_payload(session, event))
    except review.ReviewError as exc:
        return _error(exc)
    finally:
        session.close()


@router.get("/api/change-events/{change_event_id}/agent-runs")
def list_agent_runs(request: Request, change_event_id: int):
    """Every investigation attempt for an event, with the trace each retained.

    Reads retained ``agent_runs`` rows, including a run a worker restart
    interrupted, so a partial investigation is still inspectable.
    """
    session: Session = request.app.state.session_factory()
    try:
        try:
            tenancy.owned_change_event(
                session, tenancy.get_principal(request, session), change_event_id
            )
        except review.ReviewError as exc:
            return _error(exc)
        return {
            "change_event_id": int(change_event_id),
            "agent_runs": [
                _agent_run_payload(item)
                for item in runs_for_event(session, int(change_event_id))
            ],
        }
    finally:
        session.close()


@router.post("/api/change-events/{change_event_id}/investigate")
def investigate_change_event(request: Request, change_event_id: int):
    """Run the bounded read-only agent for one confirmed version pairing.

    Human-triggered and side-effect free on claims: the only writes are the
    ``agent_runs`` trace and ``change_events.impact_report``. The investigation
    is a durable ``agent`` job (AT-019): this request claims the row and runs it
    inline so the response stays synchronous, but a process that dies mid-run
    leaves the job and its checkpointed trace for the consumer or worker.
    """
    settings = request.app.state.settings
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        try:
            event = tenancy.owned_change_event(session, principal, change_event_id)
        except review.ReviewError as exc:
            return _error(exc)
        if event.status != "pending_confirmation":
            return JSONResponse(
                {
                    "detail": (
                        f"change event is {event.status}; only a pending_confirmation "
                        "event can be investigated"
                    )
                },
                status_code=409,
            )
        owner = f"investigate:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        # Queue and lease in one commit. Enqueueing first would leave the row
        # briefly ``queued``, where the in-process consumer can claim it: this
        # request then reports 409 while an investigation runs under another
        # owner, which is invisible to the caller and was observed as a CI-only
        # failure of AT-033 on the SQLite job.
        job = claim_agent_job(
            session,
            int(event.id),
            owner=owner,
            lease_seconds=settings.jobs_lease_seconds,
            max_attempts=settings.jobs_max_attempts,
        )
        if job is None:
            return JSONResponse(
                {
                    "detail": (
                        "an investigation for this change event is already queued "
                        "or running"
                    )
                },
                status_code=409,
            )
        try:
            run = run_investigation(session, int(event.id))
        except ValueError as exc:
            # The report failed schema/ID validation: no guess is persisted.
            detail = f"investigation refused the report: {exc}"
            interrupt_investigation(session, int(event.id), detail)
            fail_job(session, int(job.id), detail, permanent=True, owner=owner)
            return JSONResponse({"detail": detail}, status_code=409)
        except Exception as exc:
            error = f"investigation error: {exc}"
            interrupt_investigation(session, int(event.id), error)
            fail_job(session, int(job.id), error, owner=owner)
            raise
        complete_job(session, int(job.id), owner=owner)
        session.refresh(event)
        return JSONResponse(
            {
                "change_event_id": int(event.id),
                "status": event.status,
                "agent_run": {
                    "id": int(run.id),
                    "iterations_used": run.iterations_used,
                    "outcome": run.outcome,
                    "llm_profile": run.llm_profile,
                },
            }
        )
    finally:
        session.close()


@router.post("/api/change-events/{change_event_id}/apply")
def apply_change_event(request: Request, change_event_id: int):
    """The deterministic service: apply a persisted report's recommendations.

    Flips ``verified → needs_review`` only, appends history stamped with the
    ``change_event_id``, and never verifies or publishes. Idempotent.
    """
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        tenancy.require_write(principal)
        try:
            event = tenancy.owned_change_event(session, principal, change_event_id)
        except review.ReviewError as exc:
            return _error(exc)
        if not isinstance(event.impact_report, dict):
            return JSONResponse(
                {"detail": "change event has no impact report to apply"}, status_code=409
            )
        try:
            flipped = apply_impact_report(session, int(event.id))
        except ChangeImpactError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        session.refresh(event)
        return JSONResponse(
            {
                "change_event_id": int(event.id),
                "status": event.status,
                "flipped_claim_ids": sorted({int(item) for item in flipped}),
                "affected_claim_ids": sorted(
                    {int(item) for item in (event.affected_claim_ids or [])}
                ),
            }
        )
    finally:
        session.close()
