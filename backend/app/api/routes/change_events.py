"""Change-event read endpoints (internal operator surface).

Version pairing happens in ``POST /api/documents/upload``; investigation runs the
agent and writes ``change_events.impact_report``. These routes only read.
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import AgentRun, ChangeEvent, Document, DocumentVersion

router = APIRouter()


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
