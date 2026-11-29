"""Agent investigations as durable jobs (V1.2, AT-019).

The bounded loop itself lives in ``backend.app.agent.graph`` and did not change
what it does; this module is the boundary that makes it durable:

- ``run_agent_investigation`` runs one event's investigation for a consumer;
- ``interrupt_investigation`` closes the open run when an attempt dies, keeping
  whatever trace was checkpointed and putting the event back to
  ``pending_confirmation`` so a retry (or a human) can take it again.

An investigation is idempotent in the only way that matters here: the report is
a recommendation, the run is a trace, and neither approves, verifies or publishes
anything. Re-running after a crash writes a new run and a new report; it cannot
create a claim, a publication or a second affected-claim flip.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.graph import close_unfinished_runs, run_investigation
from backend.app.models import AgentRun, ChangeEvent


def run_agent_investigation(app, change_event_id: int) -> int:
    """Run one change event's investigation; returns the ``agent_runs`` id."""
    session = app.state.session_factory()
    try:
        run = run_investigation(session, int(change_event_id))
        return int(run.id)
    finally:
        session.close()


def interrupt_investigation(session: Session, change_event_id: int, error: str) -> int:
    """Close the open run and return the event to ``pending_confirmation``.

    Rolls back first: the failure may have left the session mid-transaction, and
    checkpoints are already committed, so nothing readable is lost.
    """
    session.rollback()
    closed = close_unfinished_runs(session, int(change_event_id), error)
    event = session.get(ChangeEvent, int(change_event_id))
    if event is not None and event.status == "investigating":
        event.status = "pending_confirmation"
        session.commit()
    return closed


def runs_for_event(session: Session, change_event_id: int) -> list[AgentRun]:
    """Every attempt for one event, newest first (interrupted runs included)."""
    return list(
        session.scalars(
            select(AgentRun)
            .where(AgentRun.change_event_id == int(change_event_id))
            .order_by(AgentRun.id.desc())
        ).all()
    )
