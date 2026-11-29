"""Deterministic recency and cross-document event opening (D-048).

Which of two documents is newer is decided here, in plain Python, before the
agent runs — the agent receives the ordering and may not overturn it
(``specs/autonomous-change-impact-agent.md``). The ladder is the one
reconciliation already uses: the document's own date, then its received date,
then ingest date, then document-type reliability; a genuine tie in all four
rungs means **no ordering** (``basis="none"``), which is a contradiction rather
than a supersession.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.report import canonical_value
from backend.app.models import ChangeEvent, Claim, Document, DocumentVersion
from backend.app.reconciliation import _RELIABILITY

RECENCY_BASES = ("document_date", "received_date", "upload_date", "reliability", "none")


class CrossDocumentError(ValueError):
    """A deterministic, operator-visible rejection with a 400 meaning."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def utcnow() -> datetime:
    return datetime.now(UTC)


def _as_day(raw) -> date | None:
    """Dates arrive as strings (models), datetimes, or ``None``."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def document_type_rank(session: Session, version: DocumentVersion) -> int:
    document = session.get(Document, version.document_id)
    doc_type = (document.doc_type or "").lower() if document is not None else ""
    return _RELIABILITY.get(doc_type, 2)


def compute_recency(session: Session, version_a: int, version_b: int) -> dict:
    """Order two versions, or say honestly that they cannot be ordered."""
    first = session.get(DocumentVersion, int(version_a))
    second = session.get(DocumentVersion, int(version_b))
    if first is None or second is None:
        raise CrossDocumentError("a claimed version does not exist")

    for basis, attribute in (
        ("document_date", "doc_creation_date"),
        ("received_date", "doc_received_date"),
        ("upload_date", "uploaded_at"),
    ):
        left = _as_day(getattr(first, attribute))
        right = _as_day(getattr(second, attribute))
        if left is None or right is None or left == right:
            continue
        newer, older = (first, second) if left > right else (second, first)
        return {
            "basis": basis,
            "newer_version_id": int(newer.id),
            "older_version_id": int(older.id),
        }

    left_rank = document_type_rank(session, first)
    right_rank = document_type_rank(session, second)
    if left_rank != right_rank:
        newer, older = (first, second) if left_rank > right_rank else (second, first)
        return {
            "basis": "reliability",
            "newer_version_id": int(newer.id),
            "older_version_id": int(older.id),
        }

    return {"basis": "none", "newer_version_id": None, "older_version_id": None}


def _version_of(session: Session, claim: Claim) -> DocumentVersion:
    version = session.get(DocumentVersion, int(claim.source_document_version_id or 0))
    if version is None:
        raise CrossDocumentError(f"claim {claim.id} has no source document version")
    return version


def open_cross_document_event(
    session: Session,
    *,
    product_id: int,
    field_key: str,
    claim_ids: list[int],
) -> ChangeEvent:
    """Record two documents disagreeing about one field; investigate later.

    Writes only the event: no claim, version, document or publication changes.
    """
    ids = list(dict.fromkeys(int(item) for item in claim_ids))
    if len(ids) != 2:
        raise CrossDocumentError("a cross-document event compares exactly two claims")

    claims = [session.get(Claim, claim_id) for claim_id in ids]
    if any(claim is None for claim in claims):
        raise CrossDocumentError("a claimed claim does not exist")
    first, second = claims

    for claim in (first, second):
        if int(claim.product_id) != int(product_id):
            raise CrossDocumentError("both claims must belong to the given product")
        if claim.field_key != field_key:
            raise CrossDocumentError("both claims must belong to the given field")

    first_version = _version_of(session, first)
    second_version = _version_of(session, second)
    if int(first_version.document_id) == int(second_version.document_id):
        raise CrossDocumentError(
            "the claims belong to one document; use the upload version-pairing path"
        )
    if canonical_value(first.value) == canonical_value(second.value):
        raise CrossDocumentError("the two claims state the same value; there is nothing to compare")

    recency = compute_recency(session, first_version.id, second_version.id)
    if recency["basis"] == "none":
        # No ordering: the displaced side is the verified claim, the rival is the other.
        verified = [claim for claim in (first, second) if claim.status == "verified"]
        if len(verified) == 1:
            displaced = _version_of(session, verified[0])
            rival = second_version if displaced.id == first_version.id else first_version
        else:
            displaced, rival = first_version, second_version
        older_version_id, newer_version_id = int(displaced.id), int(rival.id)
    else:
        older_version_id = recency["older_version_id"]
        newer_version_id = recency["newer_version_id"]

    newer_version = session.get(DocumentVersion, newer_version_id)
    event = ChangeEvent(
        document_id=int(newer_version.document_id),
        kind="cross_document",
        field_key=field_key,
        recency=recency,
        old_version_id=int(older_version_id),
        new_version_id=int(newer_version_id),
        status="pending_confirmation",
        detected_at=utcnow(),
    )
    session.add(event)
    session.commit()
    return event


def auto_open_cross_document_events(
    session: Session, *, product_id: int, version_id: int
) -> list[ChangeEvent]:
    """Open an event only where the disagreement affects a **verified** claim.

    Runs in the ingestion validation pass. Everything else stays in the
    reconciliation panel, where a human can open an event deliberately — agent
    spend follows publication risk, not every competing claim (D-048).
    """
    version = session.get(DocumentVersion, int(version_id))
    if version is None:
        return []
    new_claims = session.scalars(
        select(Claim).where(Claim.source_document_version_id == int(version_id))
    ).all()
    if not new_claims:
        return []
    verified = session.scalars(
        select(Claim).where(
            Claim.product_id == int(product_id), Claim.status == "verified"
        )
    ).all()

    opened: list[ChangeEvent] = []
    handled: set[tuple[str, int]] = set()
    for claim in new_claims:
        if claim.value is None or claim.status == "rejected":
            continue
        for rival in verified:
            if rival.field_key != claim.field_key:
                continue
            if "supplier_lot" in {claim.evidence_scope, rival.evidence_scope}:
                continue
            if canonical_value(claim.value) == canonical_value(rival.value):
                continue
            rival_version = session.get(
                DocumentVersion, int(rival.source_document_version_id or 0)
            )
            if rival_version is None or rival_version.document_id == version.document_id:
                continue
            key = (claim.field_key, int(rival.id))
            if key in handled:
                continue
            handled.add(key)
            if _event_exists(session, claim.field_key, rival_version.id, version.id):
                continue
            opened.append(
                open_cross_document_event(
                    session,
                    product_id=int(product_id),
                    field_key=claim.field_key,
                    claim_ids=[int(claim.id), int(rival.id)],
                )
            )
    return opened


def _event_exists(
    session: Session,
    field_key: str,
    first_version_id: int,
    second_version_id: int,
) -> bool:
    """One open event per (field, version pair).

    Two documents that disagree about two fields are two disagreements and open
    two events; re-ingesting one document must open neither again.
    """
    rows = session.scalars(
        select(ChangeEvent).where(ChangeEvent.kind == "cross_document")
    ).all()
    wanted = {int(first_version_id), int(second_version_id)}
    for event in rows:
        if event.status == "resolved":
            continue
        if event.field_key != field_key:
            continue
        if {int(event.old_version_id or 0), int(event.new_version_id or 0)} == wanted:
            return True
    return False
