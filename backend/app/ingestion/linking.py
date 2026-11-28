"""Claim creation, evidence linking and deterministic validation.

Deterministic services own claim rows, evidence links, conflict records and
status transitions. The extractor only proposes candidate values; RuleGrader
grades support for the source evidence unit and cross-claim conflicts are
detected on scalar values (``specs/claim-lifecycle.md``).
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import (
    Claim,
    ClaimConflict,
    ClaimEvidence,
    ClaimStatusHistory,
)

_ACTIVE_STATUSES = ("extracted", "needs_review")

# Fields whose competing claims are legitimate content, not a value conflict:
# material/composition lists, identity aliases and free-text prose
# (``specs/requirements.md`` field set; ``specs/claim-lifecycle.md``).
MULTI_VALUE_FIELDS = frozenset(
    {
        "main_materials",
        "other_materials",
        "alloy",
        "composition",
        "product_identifier",
        "product_description",
        "quality_certifications",
        "substances_of_concern",
        "repairability_disassembly",
        "manufacturing_process",
    }
)


def is_conflict_comparable(claim: Claim) -> bool:
    """Only single-valued, non-gap, non-lot claims can compete for one field.

    Lot-scoped values describe different batches of the same field, so a per-lot
    table never conflicts with itself or with the supplier-typical value
    (``docs/decisions-log.md`` D-025). The applicability question those rows
    raise belongs to the change-impact report, not to ``claim_conflicts``.
    """
    if claim.value is None:
        return False
    if claim.evidence_scope == "supplier_lot":
        return False
    meta = claim.extraction_meta if isinstance(claim.extraction_meta, dict) else {}
    if meta.get("is_gap") is True:
        return False
    return claim.field_key not in MULTI_VALUE_FIELDS


def _canonical(value) -> str:
    """Normalized comparison key so 35, "35" and "35 %" collide."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{round(float(value), 4):.4f}"
    text = str(value).strip().lower()
    try:
        return f"{round(float(text.rstrip('% ').strip()), 4):.4f}"
    except ValueError:
        return " ".join(text.split())


def _record_transition(session: Session, claim: Claim, to_status: str, reason: dict) -> None:
    session.add(
        ClaimStatusHistory(
            claim_id=claim.id,
            from_status=claim.status,
            to_status=to_status,
            reason=reason,
        )
    )


def create_claims(
    session: Session,
    *,
    product,
    version,
    candidates: list[dict],
    judge,
    doc_type: str | None,
) -> list[Claim]:
    created: list[Claim] = []
    graded: list[tuple[Claim, str]] = []
    for candidate in candidates:
        is_gap = bool(candidate.get("is_gap"))
        claim = Claim(
            product_id=product.id,
            field_key=candidate["field_key"],
            value=candidate["value"],
            unit=candidate.get("unit"),
            evidence_scope=candidate.get("evidence_scope") or "unknown",
            status="needs_review" if is_gap else "extracted",
            origin="llm",
            edited_by_operator=False,
            extraction_meta={
                "doc_type": doc_type,
                "raw_value": candidate.get("raw_value"),
                # Present only for per-lot rows: which batch the value describes.
                "lot": candidate.get("lot"),
                "is_gap": is_gap,
                "gap_reason": candidate.get("gap_reason"),
                "evidence_unit_id": (candidate.get("evidence_unit") or {}).get("id"),
            },
            source_document_version_id=version.id,
        )
        session.add(claim)
        session.flush()
        session.add(
            ClaimStatusHistory(
                claim_id=claim.id,
                from_status=None,
                to_status=claim.status,
                reason={"code": "gap_signal" if is_gap else "extracted"},
            )
        )

        evidence_unit = candidate["evidence_unit"]
        # Grade the *verbatim* candidate (French "2,1", draft "0.3") against the
        # passage so normalization can never make a supported value look contradicted.
        graded_value = (
            None
            if is_gap
            else candidate.get("raw_value") or candidate.get("value")
        )
        assessment = judge.assess_support(
            candidate["field_key"],
            str(evidence_unit.get("text") or ""),
            graded_value,
        )
        session.add(
            ClaimEvidence(
                claim_id=claim.id,
                evidence_id=evidence_unit["id"],
                assessment=assessment["assessment"],
                assessed_by=assessment["assessed_by"],
                assessment_meta={
                    "score": assessment["score"],
                    "probabilities": assessment["probabilities"],
                },
            )
        )

        if not is_gap and assessment["assessment"] != "supports":
            _record_transition(
                session, claim, "needs_review", {"code": "insufficient_support"}
            )
            claim.status = "needs_review"

        graded.append((claim, assessment["assessment"]))
        created.append(claim)

    session.flush()
    detect_conflicts(session, product_id=product.id)
    session.flush()

    # Evidence reconciliation: classify each new claim against existing claims.
    from backend.app.reconciliation import assess_new_claim

    for claim, assessment in graded:
        assess_new_claim(session, claim, assessment=assessment)
    session.flush()
    return created


def detect_conflicts(session: Session, *, product_id: int) -> list[ClaimConflict]:
    """Flag competing values for one single-valued field; gaps and multi-valued
    fields (materials, composition, identity aliases, prose) are never conflicts."""
    rows = session.scalars(
        select(Claim).where(
            Claim.product_id == product_id,
            Claim.status.in_(_ACTIVE_STATUSES),
            Claim.value.is_not(None),
        )
    ).all()

    by_field: dict[str, list[Claim]] = defaultdict(list)
    for claim in rows:
        if not is_conflict_comparable(claim):
            continue
        by_field[claim.field_key].append(claim)

    conflicts: list[ClaimConflict] = []
    for field_key, field_claims in by_field.items():
        buckets: dict[str, list[Claim]] = defaultdict(list)
        for claim in field_claims:
            buckets[_canonical(claim.value)].append(claim)
        if len(buckets) < 2:
            continue

        claim_ids = sorted(int(claim.id) for claim in field_claims)
        unresolved = session.scalars(
            select(ClaimConflict).where(
                ClaimConflict.product_id == product_id,
                ClaimConflict.field_key == field_key,
                ClaimConflict.resolved_at.is_(None),
            )
        ).first()
        if unresolved is None:
            conflict = ClaimConflict(
                product_id=product_id,
                field_key=field_key,
                claim_ids=claim_ids,
            )
            session.add(conflict)
            conflicts.append(conflict)
        else:
            conflict = unresolved
            # A later document can add another competing value; keep the open
            # conflict complete instead of ignoring the new claim.
            if set(conflict.claim_ids or []) != set(claim_ids):
                conflict.claim_ids = claim_ids
                conflicts.append(conflict)

        for claim in field_claims:
            if claim.status == "needs_review":
                continue
            _record_transition(
                session, claim, "needs_review", {"code": "conflict", "field_key": field_key}
            )
            claim.status = "needs_review"

    return conflicts
