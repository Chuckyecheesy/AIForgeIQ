"""Evidence reconciliation: classify a new claim against existing claims.

Deterministic classification (the LLM only supplies the explanation string when
available; the class and every state change are deterministic). Runs in the
ingestion validation pass after ``detect_conflicts``. Never deletes old claims or
documents and never approves anything — a newer value is only *proposed*
(``specs/requirements.md`` R17, ``specs/database-schema.md``).
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import (
    Claim,
    ClaimEvidence,
    ClaimStatusHistory,
    DocumentVersion,
    ReconciliationAssessment,
)

CLASSIFICATIONS = (
    "new",
    "correction",
    "typo",
    "duplicate",
    "superseding",
    "contradiction",
    "insufficient",
)

# Classifications that represent a real disagreement needing human review.
_CONFLICTING = frozenset({"correction", "typo", "superseding", "contradiction"})

_ACTIVE_STATUSES = ("extracted", "needs_review")

# Document-type reliability rank (higher = more authoritative).
_RELIABILITY = {
    "certificate": 5,
    "mill_certificate": 5,
    "invoice": 4,
    "spec": 4,
    "spec_sheet": 4,
    "drawing": 4,
    "bom": 3,
    "packing_slip": 3,
    "supplier_declaration": 3,
    "email": 2,
    "draft": 1,
    "note": 1,
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def _canonical(value) -> str:
    from backend.app.ingestion.linking import _canonical as link_canonical

    return link_canonical(value)


def _digits(value) -> str:
    text = str(value)
    return "".join(sorted(ch for ch in text if ch.isdigit()))


def _doc_date(session: Session, version_id: int | None) -> datetime | None:
    if version_id is None:
        return None
    version = session.get(DocumentVersion, version_id)
    if version is None:
        return None
    for raw in (version.doc_creation_date, version.doc_received_date, version.uploaded_at):
        if raw is None:
            continue
        if isinstance(raw, datetime):
            return raw
        try:
            return datetime.fromisoformat(str(raw))
        except ValueError:
            continue
    return None


def _reliability(session: Session, claim: Claim) -> int:
    meta = claim.extraction_meta if isinstance(claim.extraction_meta, dict) else {}
    doc_type = (meta.get("doc_type") or "").lower()
    return _RELIABILITY.get(doc_type, 2)


def _is_newer(session: Session, new_claim: Claim, existing: Claim) -> bool:
    new_date = _doc_date(session, new_claim.source_document_version_id)
    old_date = _doc_date(session, existing.source_document_version_id)
    # Calendar days, not timestamps: ingestion time within a day is arrival
    # order, which never makes a document authoritative (D-048).
    if new_date is not None and old_date is not None and new_date.date() != old_date.date():
        return new_date.date() > old_date.date()
    # A higher-reliability source supersedes a lower one; equal-reliability
    # formal documents with no date difference are a contradiction, not a
    # supersession (ingestion order does not make a document authoritative).
    new_rel = _reliability(session, new_claim)
    old_rel = _reliability(session, existing)
    if new_rel != old_rel:
        return new_rel > old_rel
    return False


def _is_draft(claim: Claim) -> bool:
    if claim.origin == "manual":
        return True
    meta = claim.extraction_meta if isinstance(claim.extraction_meta, dict) else {}
    return meta.get("doc_type") == "draft"


def _classify(session: Session, new_claim: Claim, existing: Claim, assessment: str) -> str:
    if assessment != "supports":
        return "insufficient"
    if _canonical(new_claim.value) == _canonical(existing.value):
        return "duplicate"
    # A newer formal source corrects an earlier draft/manual value.
    if _is_draft(existing):
        return "correction"
    # Same digit multiset, different order = a transcription/transposition typo.
    if _digits(new_claim.value) and _digits(new_claim.value) == _digits(existing.value):
        return "typo"
    if _is_newer(session, new_claim, existing):
        return "superseding"
    return "contradiction"


def _explanation(classification: str, new_claim: Claim, existing: Claim) -> str:
    templates = {
        "new": "No prior comparable claim for this field; recorded as new information.",
        "duplicate": "The new claim matches an existing value; kept as a duplicate.",
        "typo": "Values share the same digits in a different order; likely a transcription typo.",
        "correction": "A newer formal source corrects an earlier draft/manual value.",
        "superseding": "A newer, more reliable source supersedes the earlier value.",
        "contradiction": "Two credible sources disagree; flagged for human review.",
        "insufficient": "The new claim lacks sufficient evidence support.",
    }
    return templates.get(classification, "Compared against existing claims.")


def assess_new_claim(
    session: Session,
    new_claim: Claim,
    *,
    assessment: str = "supports",
    llm_explanation: str | None = None,
) -> ReconciliationAssessment | None:
    """Compare ``new_claim`` to existing active claims for the same field.

    Skips multi-valued fields and supplier-lot rows (they never conflict). Returns
    the persisted assessment, or ``None`` when there is nothing comparable.
    """
    from backend.app.ingestion.linking import is_conflict_comparable

    if not is_conflict_comparable(new_claim):
        return None

    existing_rows = session.scalars(
        select(Claim)
        .where(
            Claim.product_id == new_claim.product_id,
            Claim.field_key == new_claim.field_key,
            # A rejected claim has left the working set: it is never the
            # comparison baseline for a new value.
            Claim.status.in_(_ACTIVE_STATUSES + ("verified",)),
            Claim.id != new_claim.id,
        )
        .order_by(Claim.id)
    ).all()
    comparable = [claim for claim in existing_rows if is_conflict_comparable(claim)]
    if not comparable:
        return None

    # The most authoritative existing claim is the comparison baseline.
    baseline = max(comparable, key=lambda claim: (_reliability(session, claim), claim.id))
    classification = _classify(session, new_claim, baseline, assessment)

    evidence_ids = session.scalars(
        select(ClaimEvidence.evidence_id).where(ClaimEvidence.claim_id == new_claim.id)
    ).all()

    record = ReconciliationAssessment(
        product_id=new_claim.product_id,
        field_key=new_claim.field_key,
        new_claim_id=new_claim.id,
        existing_claim_ids=sorted(int(claim.id) for claim in comparable),
        classification=classification,
        ai_explanation=llm_explanation or _explanation(classification, new_claim, baseline),
        evidence_ids=[int(item) for item in evidence_ids],
    )
    session.add(record)
    session.flush()

    if classification in _CONFLICTING and new_claim.status != "needs_review":
        session.add(
            ClaimStatusHistory(
                claim_id=new_claim.id,
                from_status=new_claim.status,
                to_status="needs_review",
                reason={
                    "code": "reconciliation",
                    "classification": classification,
                    "reconciliation_assessment_id": record.id,
                },
            )
        )
        new_claim.status = "needs_review"

    session.flush()
    return record


def serialize_assessment(record: ReconciliationAssessment) -> dict:
    return {
        "id": record.id,
        "product_id": record.product_id,
        "field_key": record.field_key,
        "new_claim_id": record.new_claim_id,
        "existing_claim_ids": record.existing_claim_ids,
        "classification": record.classification,
        "ai_explanation": record.ai_explanation,
        "evidence_ids": record.evidence_ids,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "resolved_approval_id": record.resolved_approval_id,
    }