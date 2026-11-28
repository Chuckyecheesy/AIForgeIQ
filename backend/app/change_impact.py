"""Deterministic change-event application.

The agent recommends; this module applies. It moves affected ``verified`` claims
to ``needs_review`` — append-only, stamped with the ``change_event_id`` — and
resolves the event once the operator has re-decided every affected claim
(``specs/autonomous-change-impact-agent.md``, ``specs/claim-lifecycle.md``).

Nothing here can verify a claim or publish a passport.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.report import FLIP_ACTION
from backend.app.models import ChangeEvent, Claim, ClaimStatusHistory

DECIDED_STATUSES = ("verified", "rejected")


class ChangeImpactError(Exception):
    """A deterministic, operator-visible rejection of an application request."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _report_targets(event: ChangeEvent) -> list[int]:
    report = event.impact_report if isinstance(event.impact_report, dict) else {}
    ids = [
        int(item["claim_id"])
        for item in report.get("affected_claims") or []
        if isinstance(item, dict) and item.get("claim_id") is not None
    ]
    for action in report.get("recommended_actions") or []:
        if isinstance(action, dict) and action.get("action") == FLIP_ACTION:
            ids.extend(int(target) for target in action.get("targets") or [])
    return sorted(dict.fromkeys(ids))


def apply_impact_report(session: Session, change_event_id: int) -> list[int]:
    """Flip affected verified claims to needs_review; idempotent, never verifies."""
    event = session.get(ChangeEvent, int(change_event_id))
    if event is None:
        raise ChangeImpactError(404, "change event not found")
    if not isinstance(event.impact_report, dict):
        raise ChangeImpactError(409, "change event has no impact report to apply")

    flipped: list[int] = []
    for claim_id in _report_targets(event):
        claim = session.get(Claim, claim_id)
        if claim is None or claim.status != "verified":
            continue
        session.add(
            ClaimStatusHistory(
                claim_id=claim.id,
                from_status="verified",
                to_status="needs_review",
                reason={"code": "change_event_impact", "change_event_id": int(event.id)},
            )
        )
        claim.status = "needs_review"
        claim.updated_at = utcnow()
        flipped.append(int(claim.id))

    if flipped:
        event.affected_claim_ids = flipped
    session.commit()
    return flipped


def reconcile_change_events(session: Session) -> list[int]:
    """Resolve applied change events whose affected claims are all decided again."""
    applied = session.scalars(
        select(ChangeEvent).where(ChangeEvent.status == "report_ready")
    ).all()
    resolved: list[int] = []
    for event in applied:
        affected = [int(item) for item in (event.affected_claim_ids or [])]
        if not affected:
            continue
        claims = [session.get(Claim, claim_id) for claim_id in affected]
        if any(claim is None for claim in claims):
            continue
        if all(claim.status in DECIDED_STATUSES for claim in claims):
            event.status = "resolved"
            event.resolved_at = utcnow()
            resolved.append(int(event.id))
    if resolved:
        session.commit()
    return resolved
