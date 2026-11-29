"""Change-event surface: reads plus the two human-triggered actions (D-044).

Version pairing happens in ``POST /api/documents/upload``. ``…/investigate`` runs
the bounded read-only agent loop and persists ``agent_runs`` + the impact report;
``…/apply`` is the deterministic service that moves affected verified claims to
``needs_review``. They are separate calls on purpose: one request that let agent
output mutate claim state would erase the boundary AT-016 guards.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.graph import run_investigation
from backend.app.change_impact import ChangeImpactError, apply_impact_report
from backend.app.models import AgentRun, ChangeEvent, Document, DocumentVersion

router = APIRouter()


def _reset_to_pending(session: Session, change_event_id: int) -> None:
    """A failed run must not strand the event in ``investigating`` (D-044)."""
    session.rollback()
    event = session.get(ChangeEvent, change_event_id)
    if event is not None and event.status == "investigating":
        event.status = "pending_confirmation"
        session.commit()


def _iso(value):
    return value.isoformat() if value is not None else None


def _version_no(session: Session, version_id: int | None) -> int | None:
    """The document's version number — the id in ``…_version_id`` is a row id."""
    if version_id is None:
        return None
    version = session.get(DocumentVersion, int(version_id))
    return version.version_no if version is not None else None


def _event_payload(session: Session, event: ChangeEvent) -> dict:
    document = session.get(Document, event.document_id)
    run = session.get(AgentRun, event.agent_run_id) if event.agent_run_id else None
    return {
        "id": event.id,
        "document_id": event.document_id,
        "document_title": document.title if document is not None else None,
        "product_id": document.product_id if document is not None else None,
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
                "jev_profile": run.jev_profile,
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
    }


@router.get("/api/change-events")
def list_change_events(
    request: Request, product_id: int | None = Query(default=None)
):
    session: Session = request.app.state.session_factory()
    try:
        statement = select(ChangeEvent).order_by(ChangeEvent.id)
        if product_id is not None:
            statement = statement.join(
                Document, ChangeEvent.document_id == Document.id
            ).where(Document.product_id == int(product_id))
        events = session.scalars(statement).all()
        return {"change_events": [_event_payload(session, event) for event in events]}
    finally:
        session.close()


@router.get("/api/change-events/{change_event_id}")
def change_event_detail(request: Request, change_event_id: int):
    session: Session = request.app.state.session_factory()
    try:
        event = session.get(ChangeEvent, change_event_id)
        if event is None:
            return JSONResponse({"detail": "change event not found"}, status_code=404)
        return _event_payload(session, event)
    finally:
        session.close()


@router.post("/api/change-events/{change_event_id}/investigate")
def investigate_change_event(request: Request, change_event_id: int):
    """Run the bounded read-only agent for one confirmed version pairing.

    Human-triggered and side-effect free on claims: the only writes are the
    ``agent_runs`` trace and ``change_events.impact_report``.
    """
    session: Session = request.app.state.session_factory()
    try:
        event = session.get(ChangeEvent, change_event_id)
        if event is None:
            return JSONResponse({"detail": "change event not found"}, status_code=404)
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
        try:
            run = run_investigation(session, int(event.id))
        except ValueError as exc:
            # The report failed schema/ID validation: no guess is persisted.
            _reset_to_pending(session, change_event_id)
            return JSONResponse(
                {"detail": f"investigation refused the report: {exc}"}, status_code=409
            )
        except Exception:
            _reset_to_pending(session, change_event_id)
            raise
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
        event = session.get(ChangeEvent, change_event_id)
        if event is None:
            return JSONResponse({"detail": "change event not found"}, status_code=404)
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
