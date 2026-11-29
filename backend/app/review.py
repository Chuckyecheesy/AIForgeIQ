"""Phase 4 — deterministic review, completeness and passport publication.

Human approval is the only path to ``verified``; the passport is an immutable,
allow-listed projection of verified claims with a stable ``public_id``
(``specs/claim-lifecycle.md``, ``specs/api-specification.md``). No LLM or agent
path exists in this module: the actor guard rejects non-operator actors before
any state change.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models import (
    ApprovalRecord,
    ChangeEvent,
    Claim,
    ClaimConflict,
    ClaimEvidence,
    ClaimStatusHistory,
    Document,
    DocumentVersion,
    Evidence,
    Manufacturer,
    PassportVersion,
    Product,
)

BLOCKS: dict[str, tuple[str, ...]] = {
    "identity": (
        "product_name",
        "product_identifier",
        "manufacturer",
        "product_description",
        "drawing_revision",
    ),
    "materials": (
        "main_materials",
        "alloy",
        "composition",
        "filler_metal",
        "other_materials",
        "net_mass_kg",
    ),
    "origin": (
        "country_of_manufacture",
        "manufacturing_site",
        "material_supplier",
        "supplier_site",
        "country_of_metal_cast",
        "hs_code",
        "manufacturing_process",
    ),
    "sustainability": (
        "recycled_content",
        "carbon_footprint_per_kg",
        "carbon_footprint_per_part",
        "substances_of_concern",
        "end_of_life_recyclability",
        "repairability_disassembly",
        "quality_certifications",
    ),
}

FIELD_BLOCKS: dict[str, str] = {
    field: block for block, fields in BLOCKS.items() for field in fields
}
TOTAL_FIELDS = len(FIELD_BLOCKS)
SCOPES = ("product_level", "supplier_lot", "supplier_typical", "unknown")

# Manual entry also accepts internal calculation-input keys (never public, never
# in the completeness denominator). They keep full provenance and feed the
# deterministic calculation engine (``backend/app/calculations.py``).
from backend.app.calculations import CALC_INPUT_FIELDS

ALLOWED_MANUAL_FIELDS = set(FIELD_BLOCKS) | set(CALC_INPUT_FIELDS)

_AGENT_ACTORS = {"agent", "llm", "model", "ai", "bot"}

_ACTIVE_STATUSES = ("extracted", "needs_review")


class ReviewError(Exception):
    """A deterministic, operator-visible rejection (never a silent no-op)."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def utcnow() -> datetime:
    return datetime.now(UTC)


def _reconcile_change_events(session: Session) -> None:
    """Resolve applied change events once the operator has re-decided the claims."""
    from backend.app.change_impact import reconcile_change_events

    reconcile_change_events(session)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def ensure_human_actor(actor: str | None) -> str:
    """Approvals and publications reduce to human action (AT-016)."""
    name = (actor or "").strip() or "operator"
    lowered = name.lower()
    if "agent" in lowered or lowered in _AGENT_ACTORS:
        raise ReviewError(
            403,
            "approval and publication are human-only; agent actors are rejected",
        )
    return name


def _append_history(session: Session, claim: Claim, to_status: str, reason: dict) -> None:
    session.add(
        ClaimStatusHistory(
            claim_id=claim.id,
            from_status=claim.status,
            to_status=to_status,
            reason=reason,
        )
    )


def _add_approval_record(
    session: Session,
    *,
    product_id: int | None,
    activity: str,
    actor: str,
    human_name: str | None,
    decision: str,
    previous_value=None,
    proposed_value=None,
    final_value=None,
    reason: str | None = None,
    evidence_ids: list[int] | None = None,
    calculation_ids: list[int] | None = None,
    claim_id: int | None = None,
    reconciliation_assessment_id: int | None = None,
) -> ApprovalRecord:
    record = ApprovalRecord(
        product_id=product_id,
        activity=activity,
        actor=actor,
        human_name=human_name,
        decision=decision,
        previous_value=previous_value,
        proposed_value=proposed_value,
        final_value=final_value,
        reason=reason,
        evidence_ids=evidence_ids,
        calculation_ids=calculation_ids,
        claim_id=claim_id,
        reconciliation_assessment_id=reconciliation_assessment_id,
    )
    session.add(record)
    session.flush()
    return record


def _recalculate(session: Session, product_id: int | None) -> None:
    """Recompute dependent calculations after an approved value changed."""
    if product_id is None:
        return
    from backend.app.calculations import recalculate_product

    recalculate_product(session, product_id)


def get_claim(session: Session, claim_id: int) -> Claim:
    claim = session.get(Claim, claim_id)
    if claim is None:
        raise ReviewError(404, "claim not found")
    return claim


_REJECTED_CLAIM = "claim no longer exists: it was rejected; enter a new claim"


def _live_claim(session: Session, claim_id: int) -> Claim:
    """A rejected claim has left the working set; no action may revive it.

    Its history and audit rows stay readable, but a rejection is final for that
    claim: a replacement is a new claim (``specs/claim-lifecycle.md``).
    """
    claim = get_claim(session, claim_id)
    if claim.status == "rejected":
        raise ReviewError(409, _REJECTED_CLAIM)
    return claim


def has_document_conflict(session: Session, claim: Claim) -> bool:
    """Whether another source disagrees about this claim's field.

    ``override`` replaces a value and verifies it in one act, so it stays tied to
    a real disagreement between documents: an open ``claim_conflicts`` group
    containing the claim, or an unresolved ``cross_document`` change event for
    the same product and field. An ordinary correction is an edit, which never
    verifies by itself.
    """
    if claim.product_id is None:
        return False
    open_conflicts = session.scalars(
        select(ClaimConflict).where(
            ClaimConflict.product_id == claim.product_id,
            ClaimConflict.resolved_at.is_(None),
        )
    ).all()
    for conflict in open_conflicts:
        if int(claim.id) in {int(item) for item in (conflict.claim_ids or [])}:
            return True
    event = session.execute(
        select(ChangeEvent.id)
        .join(Document, Document.id == ChangeEvent.document_id)
        .where(
            Document.product_id == claim.product_id,
            ChangeEvent.kind == "cross_document",
            ChangeEvent.field_key == claim.field_key,
            ChangeEvent.status != "resolved",
        )
        .limit(1)
    ).first()
    return event is not None


def serialize_claim(session: Session, claim: Claim) -> dict:
    evidence_ids = session.scalars(
        select(ClaimEvidence.evidence_id)
        .where(ClaimEvidence.claim_id == claim.id)
        .order_by(ClaimEvidence.id)
    ).all()
    return {
        "id": claim.id,
        "product_id": claim.product_id,
        "field_key": claim.field_key,
        "value": claim.value,
        "unit": claim.unit,
        "evidence_scope": claim.evidence_scope,
        "status": claim.status,
        "verification_status": claim.verification_status or claim.status,
        "origin": claim.origin,
        "edited_by_operator": bool(claim.edited_by_operator),
        "extraction_meta": claim.extraction_meta or {},
        "source_document_version_id": claim.source_document_version_id,
        "currency": claim.currency,
        "country": claim.country,
        "evidence_ids": [int(item) for item in evidence_ids],
        "created_at": _iso(claim.created_at),
        "updated_at": _iso(claim.updated_at),
    }


def manual_entry(
    session: Session,
    *,
    product: Product,
    field_key: str,
    value,
    evidence_scope: str = "unknown",
    evidence_id: int | None = None,
    actor: str | None = None,
) -> Claim:
    """Degraded-mode path: an operator-entered candidate claim, never verified."""
    operator = ensure_human_actor(actor)
    if field_key not in ALLOWED_MANUAL_FIELDS:
        raise ReviewError(422, f"unknown field: {field_key!r}")
    scope = evidence_scope or "unknown"
    if scope not in SCOPES:
        raise ReviewError(422, f"unknown evidence_scope: {scope!r}")

    if evidence_id is not None and session.get(Evidence, evidence_id) is None:
        raise ReviewError(404, "evidence unit not found")

    claim = Claim(
        product_id=product.id,
        field_key=field_key,
        value=value,
        unit=None,
        evidence_scope=scope,
        status="needs_review",
        verification_status="needs_review",
        origin="manual",
        edited_by_operator=False,
        extraction_meta={
            "manual": True,
            "is_gap": value is None,
            "raw_value": value,
            "doc_type": None,
            "gap_reason": None,
            "operator": operator,
        },
    )
    session.add(claim)
    session.flush()
    # First transition: the claim did not exist before this row.
    session.add(
        ClaimStatusHistory(
            claim_id=claim.id,
            from_status=None,
            to_status="needs_review",
            reason={"code": "manual_entry", "operator": operator},
        )
    )

    if evidence_id is not None:
        session.add(
            ClaimEvidence(
                claim_id=claim.id,
                evidence_id=evidence_id,
                assessment="supports",
                # The person who linked the passage, not a placeholder: the same
                # identity rule approvals follow (D-082).
                assessed_by=operator,
                assessment_meta={"source": "manual_link", "operator": operator},
            )
        )

    session.commit()
    return claim


def approve_claim(
    session: Session,
    claim_id: int,
    *,
    actor: str | None = None,
    human_name: str | None = None,
) -> Claim:
    operator = ensure_human_actor(actor)
    claim = _live_claim(session, claim_id)
    previous = claim.value
    if claim.status != "verified":
        _append_history(
            session,
            claim,
            "verified",
            {"code": "operator_approval", "operator": operator},
        )
        claim.status = "verified"
    claim.verification_status = "verified"
    claim.updated_at = utcnow()
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="accept",
        previous_value=previous,
        proposed_value=claim.value,
        final_value=claim.value,
        claim_id=claim.id,
    )
    session.commit()
    _recalculate(session, claim.product_id)
    session.commit()
    _reconcile_change_events(session)
    return claim


#: The vocabulary a human may set on one claim↔evidence link.
EVIDENCE_ASSESSMENTS = ("supports", "contradicts", "insufficient")


def assess_claim_evidence(
    session: Session,
    claim_id: int,
    evidence_id: int,
    *,
    assessment: str,
    reason: str | None = None,
    actor: str | None = None,
) -> tuple[ClaimEvidence, Claim]:
    """Operator judgment over one cited passage (the Evidence Intelligence loop).

    ``supports`` confirms the passage; ``contradicts``/``insufficient`` record
    that it does not carry the value, and a verified claim returns to
    ``needs_review`` so it cannot publish on support a person has withdrawn.
    """
    operator = ensure_human_actor(actor)
    if assessment not in EVIDENCE_ASSESSMENTS:
        raise ReviewError(422, f"unknown assessment: {assessment!r}")
    claim = _live_claim(session, claim_id)
    link = session.scalars(
        select(ClaimEvidence).where(
            ClaimEvidence.claim_id == claim_id,
            ClaimEvidence.evidence_id == evidence_id,
        )
    ).first()
    if link is None:
        raise ReviewError(404, "evidence unit is not linked to this claim")
    note = (reason or "").strip()
    if assessment != "supports" and not note:
        raise ReviewError(400, "a non-supporting assessment requires a reason")

    previous = link.assessment
    link.assessment = assessment
    link.assessed_by = operator
    link.assessment_meta = {
        **(link.assessment_meta or {}),
        "overridden": True,
        "previous_assessment": previous,
        "operator": operator,
        "operator_reason": note or None,
    }
    withdrawn = assessment != "supports" and claim.status == "verified"
    if withdrawn:
        _append_history(
            session,
            claim,
            "needs_review",
            {
                "code": "evidence_assessment_override",
                "evidence_id": evidence_id,
                "assessment": assessment,
                "operator": operator,
                "operator_reason": note or None,
            },
        )
        claim.status = "needs_review"
        claim.verification_status = "needs_review"
        claim.updated_at = utcnow()
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=None,
        decision="accept" if assessment == "supports" else "reject",
        previous_value=claim.value,
        proposed_value=claim.value,
        final_value=claim.value if assessment == "supports" else None,
        reason=note or None,
        evidence_ids=[evidence_id],
        claim_id=claim.id,
    )
    session.commit()
    if withdrawn:
        # The claim stopped being verified, so a value derived from it can no
        # longer be approved: recalculate exactly as approve/reject do.
        _recalculate(session, claim.product_id)
        session.commit()
    return link, claim


def reject_claim(
    session: Session,
    claim_id: int,
    reason: str | None,
    *,
    actor: str | None = None,
    human_name: str | None = None,
) -> Claim:
    operator = ensure_human_actor(actor)
    if not (reason or "").strip():
        raise ReviewError(400, "rejection requires a reason")
    claim = _live_claim(session, claim_id)
    _append_history(
        session,
        claim,
        "rejected",
        {
            "code": "operator_rejection",
            "operator": operator,
            "operator_reason": reason.strip(),
        },
    )
    claim.status = "rejected"
    claim.verification_status = "rejected"
    claim.updated_at = utcnow()
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="reject",
        previous_value=claim.value,
        proposed_value=claim.value,
        final_value=None,
        reason=reason.strip(),
        claim_id=claim.id,
    )
    session.commit()
    _recalculate(session, claim.product_id)
    session.commit()
    _reconcile_change_events(session)
    return claim


def edit_claim(
    session: Session,
    claim_id: int,
    value,
    *,
    actor: str | None = None,
    human_name: str | None = None,
    evidence_ids: list[int] | None = None,
    evidence_scope: str | None = None,
) -> Claim:
    """Amend a claim a person can still decide: value, scope and citations.

    Edit is always available (a manual claim, a corrected number, a passage the
    operator found by hand). It only *adds* evidence links — history is
    append-only — and returns the claim to ``needs_review``; it never verifies
    by itself. A rejected claim is gone and cannot be edited.
    """
    operator = ensure_human_actor(actor)
    claim = _live_claim(session, claim_id)
    if evidence_scope is not None and evidence_scope not in SCOPES:
        raise ReviewError(422, f"unknown evidence_scope: {evidence_scope!r}")

    new_links: list[int] = []
    for evidence_id in sorted({int(item) for item in (evidence_ids or [])}):
        if session.get(Evidence, evidence_id) is None:
            raise ReviewError(404, f"evidence unit not found: {evidence_id}")
        linked = session.scalars(
            select(ClaimEvidence).where(
                ClaimEvidence.claim_id == claim.id,
                ClaimEvidence.evidence_id == evidence_id,
            )
        ).first()
        if linked is None:
            new_links.append(evidence_id)

    previous = claim.value
    previous_status = claim.status
    reason: dict = {
        "code": "operator_edit",
        "operator": operator,
        "previous_value": previous,
    }
    if evidence_scope is not None:
        reason["previous_evidence_scope"] = claim.evidence_scope
    if new_links:
        reason["added_evidence_ids"] = new_links

    _append_history(session, claim, "needs_review", reason)
    claim.value = value
    if evidence_scope is not None:
        claim.evidence_scope = evidence_scope
    claim.edited_by_operator = True
    claim.status = "needs_review"
    claim.verification_status = "needs_review"
    claim.updated_at = utcnow()
    meta = dict(claim.extraction_meta or {})
    meta.setdefault("original_value", previous)
    meta["edited_by_operator"] = True
    claim.extraction_meta = meta
    for evidence_id in new_links:
        session.add(
            ClaimEvidence(
                claim_id=claim.id,
                evidence_id=evidence_id,
                assessment="supports",
                assessed_by=operator,
                assessment_meta={"source": "operator_edit", "operator": operator},
            )
        )
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="edit",
        previous_value=previous,
        proposed_value=value,
        final_value=None,
        evidence_ids=new_links or None,
        claim_id=claim.id,
    )
    session.commit()
    if previous_status == "verified":
        # An edit un-verifies the claim, so dependent calculations recompute.
        _recalculate(session, claim.product_id)
        session.commit()
    return claim


def override_claim(
    session: Session,
    claim_id: int,
    value,
    *,
    actor: str | None = None,
    human_name: str | None = None,
    reason: str | None = None,
) -> Claim:
    """Override with a manually entered value and verify it in one act.

    Only offered for a real conflict between documents: replacing the value and
    verifying it in one act is the discrepancy action, not a general edit.
    """
    operator = ensure_human_actor(actor)
    claim = _live_claim(session, claim_id)
    if not has_document_conflict(session, claim):
        raise ReviewError(
            409,
            "override applies only to a conflict between documents; edit the claim instead",
        )
    previous = claim.value
    _append_history(
        session,
        claim,
        "needs_review",
        {"code": "operator_override", "operator": operator, "previous_value": previous},
    )
    claim.value = value
    claim.edited_by_operator = True
    claim.status = "needs_review"
    claim.verification_status = "needs_review"
    claim.updated_at = utcnow()
    meta = dict(claim.extraction_meta or {})
    meta.setdefault("original_value", previous)
    meta["edited_by_operator"] = True
    claim.extraction_meta = meta
    # Verify in the same act.
    _append_history(
        session,
        claim,
        "verified",
        {"code": "operator_override", "operator": operator},
    )
    claim.status = "verified"
    claim.verification_status = "verified"
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="override",
        previous_value=previous,
        proposed_value=value,
        final_value=value,
        reason=reason,
        claim_id=claim.id,
    )
    session.commit()
    _recalculate(session, claim.product_id)
    session.commit()
    _reconcile_change_events(session)
    return claim


def request_evidence(
    session: Session,
    claim_id: int,
    reason: str | None,
    *,
    actor: str | None = None,
    human_name: str | None = None,
) -> Claim:
    """Request additional evidence: the claim stays needs_review (never verified)."""
    operator = ensure_human_actor(actor)
    claim = _live_claim(session, claim_id)
    _append_history(
        session,
        claim,
        "needs_review",
        {
            "code": "request_evidence",
            "operator": operator,
            "operator_reason": reason,
        },
    )
    claim.status = "needs_review"
    claim.verification_status = "needs_review"
    meta = dict(claim.extraction_meta or {})
    meta["needs_evidence"] = True
    claim.extraction_meta = meta
    claim.updated_at = utcnow()
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="request_evidence",
        previous_value=claim.value,
        proposed_value=claim.value,
        final_value=None,
        reason=reason,
        claim_id=claim.id,
    )
    session.commit()
    return claim


def defer_claim(
    session: Session,
    claim_id: int,
    reason: str | None,
    *,
    actor: str | None = None,
    human_name: str | None = None,
) -> Claim:
    """Defer the decision: the claim stays needs_review with an audit record."""
    operator = ensure_human_actor(actor)
    claim = _live_claim(session, claim_id)
    _append_history(
        session,
        claim,
        "needs_review",
        {"code": "defer", "operator": operator, "operator_reason": reason},
    )
    claim.status = "needs_review"
    claim.verification_status = "needs_review"
    claim.updated_at = utcnow()
    _add_approval_record(
        session,
        product_id=claim.product_id,
        activity=claim.field_key,
        actor=operator,
        human_name=human_name,
        decision="defer",
        previous_value=claim.value,
        proposed_value=claim.value,
        final_value=None,
        reason=reason,
        claim_id=claim.id,
    )
    session.commit()
    return claim


def resolve_conflict(
    session: Session,
    conflict_id: int,
    *,
    approved_claim_id: int,
    rejected_claim_ids: list[int],
    operator_reason: str | None,
    actor: str | None = None,
) -> ClaimConflict:
    operator = ensure_human_actor(actor)
    if not (operator_reason or "").strip():
        raise ReviewError(400, "conflict resolution requires an operator reason")

    conflict = session.get(ClaimConflict, conflict_id)
    if conflict is None:
        raise ReviewError(404, "conflict not found")

    claim_ids = {int(item) for item in (conflict.claim_ids or [])}
    rejected = sorted({int(item) for item in rejected_claim_ids})
    if int(approved_claim_id) not in claim_ids:
        raise ReviewError(400, "approved claim is not part of this conflict")
    if not set(rejected) <= claim_ids:
        raise ReviewError(400, "rejected claims are not part of this conflict")
    if int(approved_claim_id) in rejected:
        raise ReviewError(400, "the approved claim cannot also be rejected")

    approved = _live_claim(session, int(approved_claim_id))
    _append_history(
        session,
        approved,
        "verified",
        {
            "code": "conflict_resolution",
            "conflict_id": conflict.id,
            "operator": operator,
        },
    )
    approved.status = "verified"
    approved.verification_status = "verified"
    approved.updated_at = utcnow()

    for rejected_id in rejected:
        claim = get_claim(session, rejected_id)
        if claim.status == "rejected":
            # Already gone from the working set; keep the resolution auditable
            # without reopening a decided claim.
            continue
        _append_history(
            session,
            claim,
            "rejected",
            {
                "code": "conflict_resolution",
                "conflict_id": conflict.id,
                "operator": operator,
                "operator_reason": operator_reason.strip(),
            },
        )
        claim.status = "rejected"
        claim.verification_status = "rejected"
        claim.updated_at = utcnow()

    conflict.resolved_at = utcnow()
    conflict.resolution = {
        "approved_claim_id": int(approved_claim_id),
        "rejected_claim_ids": rejected,
        "operator_reason": operator_reason.strip(),
    }
    _add_approval_record(
        session,
        product_id=conflict.product_id,
        activity=conflict.field_key or "conflict",
        actor=operator,
        human_name=None,
        decision="accept",
        previous_value=None,
        proposed_value=approved.value,
        final_value=approved.value,
        reason=operator_reason.strip(),
        claim_id=approved.id,
    )
    session.commit()
    _recalculate(session, conflict.product_id)
    session.commit()
    return conflict


def _verified_by_field(session: Session, product_id: int) -> dict[str, Claim]:
    rows = session.scalars(
        select(Claim)
        .where(Claim.product_id == product_id, Claim.status == "verified")
        .order_by(Claim.id)
    ).all()
    latest: dict[str, Claim] = {}
    for claim in rows:
        latest[claim.field_key] = claim
    return latest


# External research is evidence *about* the rules, never proof of the product's
# own value (``specs/web-research.md``, ``docs/decisions-log.md`` D-027/D-029).
EXTERNAL_RESEARCH_DOC_TYPE = "web_research"


EVIDENCE_CLASSES = ("internal", "external_only", "uncited")


def claim_evidence_classes(session: Session, claim_ids: list[int]) -> dict[str, set[int]]:
    """Split claims into internal-cited, external-only and uncited.

    - **internal** — cites at least one evidence unit from a non-research
      document, whatever else it also cites.
    - **external_only** — cites evidence, and every cited unit comes from the
      research layer.
    - **uncited** — cites nothing at all: an operator assertion with no evidence
      link. It is *not* internal support, and calling it that would overstate
      what the block actually rests on (``docs/decisions-log.md`` D-031).
    """
    classes: dict[str, set[int]] = {name: set() for name in EVIDENCE_CLASSES}
    if not claim_ids:
        return classes
    rows = session.execute(
        select(ClaimEvidence.claim_id, Document.doc_type)
        .join(Evidence, Evidence.id == ClaimEvidence.evidence_id)
        .join(DocumentVersion, DocumentVersion.id == Evidence.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(ClaimEvidence.claim_id.in_(claim_ids))
    ).all()
    cited: set[int] = set()
    cited_external: set[int] = set()
    for claim_id, doc_type in rows:
        claim_id = int(claim_id)
        cited.add(claim_id)
        if doc_type == EXTERNAL_RESEARCH_DOC_TYPE:
            cited_external.add(claim_id)
        else:
            classes["internal"].add(claim_id)
    classes["external_only"] = {
        claim_id for claim_id in cited_external if claim_id not in classes["internal"]
    }
    classes["uncited"] = {int(claim_id) for claim_id in claim_ids} - cited
    return classes


def external_only_claim_ids(session: Session, claim_ids: list[int]) -> set[int]:
    """Claim ids whose every evidence link comes from external research.

    A claim with no evidence link at all is **not** external-only: it is an
    operator assertion (manual entry without a citation), which the gate has
    always allowed. Only claims that *do* cite sources, all of them acquired by
    the research layer, are excluded from carrying a block on their own.
    """
    return claim_evidence_classes(session, claim_ids)["external_only"]


def publish_gate_report(session: Session, product_id: int) -> dict:
    """Per-block publish readiness, shared by the gate and the review surface.

    One implementation for both, so what the operator sees before pressing
    publish is exactly what ``publish_passport`` will enforce: a block needs a
    verified claim, and not every one of its verified claims may be external
    research (``specs/claim-lifecycle.md``, ``docs/decisions-log.md`` D-029).
    """
    latest = _verified_by_field(session, product_id)
    blocks: dict[str, dict] = {}
    blocking: list[str] = []
    for block, fields in BLOCKS.items():
        claims = [latest[field] for field in fields if field in latest]
        classes = claim_evidence_classes(session, [claim.id for claim in claims])
        external_only = classes["external_only"]
        if not claims:
            message = f"publish gate: block {block.title()} has no verified claim"
        elif len(external_only) == len(claims):
            message = (
                f"publish gate: block {block.title()} is supported only by external "
                "research; link at least one verified claim to an internal document"
            )
        else:
            message = None
        if message is not None:
            blocking.append(block)
        blocks[block] = {
            "verified": len(claims),
            "external_only": len(external_only),
            # Internal support is a citation to a non-research document; a bare
            # assertion is counted separately and never as internal evidence.
            "internal": len(classes["internal"]),
            "uncited": len(classes["uncited"]),
            "passes": message is None,
            "reason": message,
        }
    return {"ready": not blocking, "blocks": blocks, "blocking_blocks": blocking}


def completeness_summary(session: Session, product: Product) -> dict:
    latest = _verified_by_field(session, product.id)
    blocks = {
        block: {
            "verified": sum(1 for field in fields if field in latest),
            "total": len(fields),
        }
        for block, fields in BLOCKS.items()
    }
    verified_fields = [field for field in latest if field in FIELD_BLOCKS]
    completeness = round(len(verified_fields) / TOTAL_FIELDS * 100, 2)

    open_conflicts = session.scalars(
        select(ClaimConflict).where(
            ClaimConflict.product_id == product.id,
            ClaimConflict.resolved_at.is_(None),
        )
    ).all()
    active_claims = session.scalars(
        select(Claim).where(
            Claim.product_id == product.id,
            Claim.status.in_(_ACTIVE_STATUSES),
        )
    ).all()
    gaps = sorted({claim.field_key for claim in active_claims if claim.value is None})

    return {
        "blocks": blocks,
        "completeness_pct": completeness,
        "verified_fields": len(verified_fields),
        "total_fields": TOTAL_FIELDS,
        "open_conflicts": len(open_conflicts),
        "gaps": gaps,
        # The vocabulary the review surface accepts: the DPP field set and the
        # applicability tags. Served with the product so the pickers cannot
        # drift from what manual entry validates (D-050).
        "fields": sorted(FIELD_BLOCKS),
        # field -> passport block, so the review surface can say which part of
        # the passport a claim feeds (identity / materials / origin /
        # sustainability) instead of listing 25 flat field keys.
        "field_blocks": dict(FIELD_BLOCKS),
        "scopes": list(SCOPES),
        # What the publish button would refuse right now, block by block.
        "publish_gate": publish_gate_report(session, product.id),
    }


def _disclosure_class(claim: Claim) -> str:
    """verified | supplier-declared | estimated | unknown (passport chips)."""
    if claim.status != "verified":
        return "unknown"
    if claim.evidence_scope in ("supplier_typical", "supplier_lot"):
        return "supplier-declared"
    return "verified"


#: Document relevance values whose titles must never reach the public payload.
_UNPUBLISHABLE_RELEVANCE = {"internal", "noise", "privacy_blocked", "unsupported"}
_INTERNAL_MARKERS = ("DO NOT SHARE", "INTERNAL", "DO NOT DISTRIBUTE")


def _locator_refs(locator: dict) -> tuple[list[str], str | None]:
    """Position refs for the locator shapes the parsers emit, plus the host.

    PDF units are ``{page}``, spreadsheet units ``{sheet, row, col}`` and web
    research units ``{url, host, …}``. A URL source is identified by its host
    (kept as its own field), so refs only ever carry positions.
    """
    if not isinstance(locator, dict):
        return [], None
    refs: list[str] = []
    if locator.get("page") is not None:
        refs.append(f"p.{locator['page']}")
    if locator.get("sheet"):
        refs.append(f"sheet {locator['sheet']}")
    if locator.get("row") is not None:
        refs.append(f"row {locator['row']}")
    if locator.get("col"):
        refs.append(f"col {locator['col']}")
    return refs, locator.get("host") or None


def _source_summaries(session: Session, claims: list[Claim]) -> dict[int, list[dict]]:
    """Per-claim source summaries: document name, type and locator refs **only**.

    This is the public Source & Gap X-Ray. It names *where* a published value came
    from, never what the passage said: no evidence text, and no internal, noise
    or privacy-blocked document title can enter the payload (AT-015).
    """
    claim_ids = [int(claim.id) for claim in claims if claim.id is not None]
    if not claim_ids:
        return {}
    rows = session.execute(
        select(
            ClaimEvidence.claim_id,
            Evidence.locator,
            Document.title,
            Document.doc_type,
            Document.relevance,
            Document.parked_reason,
        )
        .join(Evidence, ClaimEvidence.evidence_id == Evidence.id)
        .join(DocumentVersion, DocumentVersion.id == Evidence.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(ClaimEvidence.claim_id.in_(claim_ids))
        .order_by(ClaimEvidence.id)
    ).all()

    summaries: dict[int, list[dict]] = {}
    for claim_id, locator, title, doc_type, relevance, parked_reason in rows:
        if parked_reason or (relevance or "").lower() in _UNPUBLISHABLE_RELEVANCE:
            continue
        name = (title or "").strip()
        if not name or any(marker in name.upper() for marker in _INTERNAL_MARKERS):
            continue
        refs, host = _locator_refs(locator if isinstance(locator, dict) else {})
        entry: dict = {"title": name, "doc_type": doc_type, "refs": refs}
        if host:
            entry["host"] = host
        bucket = summaries.setdefault(int(claim_id), [])
        key = (entry["title"], entry["doc_type"], tuple(refs))
        if all((item["title"], item["doc_type"], tuple(item["refs"])) != key for item in bucket):
            bucket.append(entry)
    return summaries


def build_projection(session: Session, product: Product) -> dict:
    """Allow-listed projection: verified values only, no evidence text."""
    latest = _verified_by_field(session, product.id)
    manufacturer = (
        session.get(Manufacturer, product.manufacturer_id)
        if product.manufacturer_id is not None
        else None
    )

    # A calculated, approved value may fill a field that has no verified claim
    # (e.g. carbon_footprint_per_part from per_kg × net_mass). It is disclosed as
    # estimated and never overrides a verified claim.
    from backend.app.calculations import latest_approved_value

    calculated = latest_approved_value(session, product.id, "carbon_footprint_per_part")

    blocks: dict[str, dict] = {}
    disclosure_classes: dict[str, str] = {}
    sources_by_claim = _source_summaries(session, list(latest.values()))
    sources: dict[str, list[dict]] = {}
    for block, fields in BLOCKS.items():
        field_payload = {}
        for field in fields:
            claim = latest.get(field)
            if claim is not None:
                field_payload[field] = {
                    "value": claim.value,
                    "unit": claim.unit,
                    "evidence_scope": claim.evidence_scope,
                }
                disclosure_classes[field] = _disclosure_class(claim)
                field_sources = sources_by_claim.get(int(claim.id))
                if field_sources:
                    sources[field] = field_sources
            elif field == "carbon_footprint_per_part" and calculated is not None:
                field_payload[field] = {
                    "value": calculated,
                    "unit": "kg CO2e",
                    "evidence_scope": "product_level",
                    "calculated": True,
                }
                disclosure_classes[field] = "estimated"
        blocks[block] = {
            "fields": field_payload,
            "verified": len(field_payload),
            "total": len(fields),
        }

    verified_fields = [field for field in latest if field in FIELD_BLOCKS]
    disclosures: list[str] = []
    if any(claim.evidence_scope == "supplier_typical" for claim in latest.values()):
        disclosures.append("supplier-typical value")
    if any(claim.evidence_scope == "supplier_lot" for claim in latest.values()):
        # A lot value describes one batch, never the product's composition
        # (``docs/decisions-log.md`` D-025): publish the disclosure with it.
        disclosures.append("supplier-lot value")
    if calculated is not None and "carbon_footprint_per_part" not in latest:
        disclosures.append("estimated (calculated)")
    certifications = latest.get("quality_certifications")
    if certifications is not None and "in progress" in str(certifications.value).lower():
        disclosures.append("ISO 9001 — in progress")

    all_active = session.scalars(
        select(Claim).where(
            Claim.product_id == product.id,
            Claim.status.in_(_ACTIVE_STATUSES),
        )
    ).all()
    # A field that is published is not "under review": the gap list is for
    # values the corpus knows but this snapshot does not publish.
    published_fields = {field for block in blocks.values() for field in block["fields"]}
    under_review = sorted({claim.field_key for claim in all_active} - published_fields)
    gap_disclosures = [f"{field}: under review" for field in under_review]
    # The same list, filed under the four cards the passport prints: a reader
    # looking at "Sustainability" wants sustainability's open fields, not one
    # alphabetical run across every block.
    under_review_set = set(under_review)
    for block_name, block_fields in BLOCKS.items():
        blocks[block_name]["under_review"] = [
            field for field in block_fields if field in under_review_set
        ]

    return {
        "public_id": product.public_id,
        "manufacturer": (
            {"name": manufacturer.name, "legal_address": manufacturer.legal_address}
            if manufacturer is not None
            else None
        ),
        "product": {
            "part_number": product.part_number,
            "customer_part_number": product.customer_part_number,
            "name": product.name,
        },
        "blocks": blocks,
        "completeness_pct": round(len(verified_fields) / TOTAL_FIELDS * 100, 2),
        "status_disclosures": disclosures,
        "disclosure_classes": disclosure_classes,
        "gap_disclosures": gap_disclosures,
        # Source & Gap X-Ray: document name / type / refs per published field.
        "sources": sources,
    }


def publish_passport(
    session: Session, product: Product, *, actor: str | None, base_url: str
) -> PassportVersion:
    operator = ensure_human_actor(actor)

    # A regulation can be cited as context, but it cannot stand in for the
    # manufacturer's own evidence: at least one claim in the block must be
    # traceable to an internal (non-research) document.
    gate = publish_gate_report(session, product.id)
    if gate["blocking_blocks"]:
        blocked = gate["blocking_blocks"][0]
        raise ReviewError(400, gate["blocks"][blocked]["reason"])

    if not product.public_id:
        product.public_id = uuid.uuid4().hex

    payload = build_projection(session, product)
    version_no = (
        session.scalar(
            select(func.max(PassportVersion.version_no)).where(
                PassportVersion.product_id == product.id
            )
        )
        or 0
    ) + 1
    published_at = utcnow()
    payload.update(
        {
            "public_id": product.public_id,
            "version": version_no,
            "published_at": published_at.isoformat(),
            "qr_target": f"{base_url.rstrip('/')}/passport/{product.public_id}",
        }
    )

    row = PassportVersion(
        product_id=product.id,
        public_id=product.public_id,
        version_no=version_no,
        payload=payload,
        published_at=published_at,
        published_by=operator,
    )
    session.add(row)
    session.commit()
    return row


def latest_passport(session: Session, public_id: str) -> PassportVersion | None:
    return session.scalars(
        select(PassportVersion)
        .where(PassportVersion.public_id == public_id)
        .order_by(PassportVersion.version_no.desc())
    ).first()


def passport_preview(session: Session, product: Product, *, base_url: str) -> dict:
    published = latest_passport(session, product.public_id) if product.public_id else None
    current = build_projection(session, product)
    current_fields = {
        field
        for block in current["blocks"].values()
        for field in block["fields"]
    }

    published_payload = published.payload if published is not None else None
    published_fields = set()
    if published_payload:
        published_fields = {
            field
            for block in published_payload.get("blocks", {}).values()
            for field in block.get("fields", {})
        }
    return {
        "published": published_payload,
        "version_no": published.version_no if published is not None else None,
        "pending": {
            "would_enter": sorted(current_fields - published_fields),
            "would_leave": sorted(published_fields - current_fields),
        },
    }


def qr_png(base_url: str, public_id: str) -> bytes:
    """QR PNG for the stable public passport URL (default qrcode rendering)."""
    import io

    import qrcode

    url = f"{base_url.rstrip('/')}/passport/{public_id}"
    image = qrcode.make(url, box_size=10, border=4)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
