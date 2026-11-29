"""Impact report schema and ID validation.

The report is the agent's only write, and it is schema-validated before it is
persisted (``specs/autonomous-change-impact-agent.md``). Every cited evidence id
and claim id must resolve to a row — a report that invents provenance is
rejected instead of being applied. An exhausted budget must state its open
questions: ``budget_exhausted`` with no questions is a guess and fails validation.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from backend.app.models import (
    ChangeEvent,
    Claim,
    DocumentVersion,
    Evidence,
)

#: V0 investigation budget ("≤6 investigation iterations").
MAX_ITERATIONS = 6

#: The recommended action the deterministic service acts on.
FLIP_ACTION = "flip_to_needs_review"


def canonical_value(value) -> str:
    """Comparison key so ``35``, ``"35"`` and ``"35 %"`` collide."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return f"{round(float(value), 4):.4f}"
    text = str(value).strip().lower()
    try:
        return f"{round(float(text.rstrip('% ').strip()), 4):.4f}"
    except ValueError:
        return " ".join(text.split())


class ChangedValue(BaseModel):
    field_key: str
    old: Any = None
    new: Any = None
    evidence_ids: list[int] = Field(default_factory=list)


class AffectedClaim(BaseModel):
    claim_id: int
    field_key: str | None = None
    severity: Literal["high", "medium", "low"] = "medium"
    reason: str = ""
    evidence_ids: list[int] = Field(default_factory=list)


class ApplicabilityFinding(BaseModel):
    question: str
    status: Literal["resolved", "unresolved"] = "unresolved"
    evidence_ids: list[int] = Field(default_factory=list)


class RecommendedAction(BaseModel):
    action: str
    targets: list[int] = Field(default_factory=list)
    evidence_ids: list[int] = Field(default_factory=list)


class SourcePair(BaseModel):
    """The two documents a cross-document report compared (D-048).

    ``newer``/``older`` are the versions the deterministic ordering produced;
    with ``recency_basis="none"`` they are still the two sides of the pair but
    neither is called newer — the basis is what carries that meaning.
    """

    newer: int | None = None
    older: int | None = None
    recency_basis: str


class ImpactReport(BaseModel):
    """The report shape of record — every documented key is required.

    A report that omits ``unresolved_questions`` (or any other section) is
    incomplete, not empty, and is rejected rather than defaulted.
    """

    change_event_id: int
    kind: Literal["revision", "cross_document"] = "revision"
    source_pair: SourcePair | None = None
    changed_values: list[ChangedValue]
    affected_claims: list[AffectedClaim]
    applicability_findings: list[ApplicabilityFinding]
    uncertainties: list[str]
    recommended_actions: list[RecommendedAction]
    unresolved_questions: list[str]
    iterations_used: int
    outcome: Literal["report_ready", "budget_exhausted"]

    @model_validator(mode="after")
    def _bounded_and_never_guessing(self) -> ImpactReport:
        if not 0 <= self.iterations_used <= MAX_ITERATIONS:
            raise ValueError(
                f"iterations_used must be within 0..{MAX_ITERATIONS} (V0 budget)"
            )
        if self.outcome == "budget_exhausted" and not self.unresolved_questions:
            raise ValueError(
                "budget_exhausted requires explicit unresolved_questions; a guess is never valid"
            )
        return self


def _evidence_ids(report: ImpactReport) -> list[int]:
    ids: list[int] = []
    for entry in report.changed_values:
        ids.extend(entry.evidence_ids)
    for claim in report.affected_claims:
        ids.extend(claim.evidence_ids)
    for finding in report.applicability_findings:
        ids.extend(finding.evidence_ids)
    for action in report.recommended_actions:
        ids.extend(action.evidence_ids)
    return ids


def _claim_ids(report: ImpactReport) -> list[int]:
    ids = [claim.claim_id for claim in report.affected_claims]
    for action in report.recommended_actions:
        if action.action == FLIP_ACTION:
            ids.extend(action.targets)
    return ids


def validate_impact_report(session: Session, payload) -> dict:
    """Validate schema + resolvable ids; return the normalized report payload."""
    report = ImpactReport.model_validate(payload)  # raises ValidationError (ValueError)

    missing_evidence = sorted(
        {
            int(evidence_id)
            for evidence_id in _evidence_ids(report)
            if session.get(Evidence, int(evidence_id)) is None
        }
    )
    if missing_evidence:
        raise ValueError(f"impact report cites unknown evidence ids: {missing_evidence}")

    missing_claims = sorted(
        {
            int(claim_id)
            for claim_id in _claim_ids(report)
            if session.get(Claim, int(claim_id)) is None
        }
    )
    if missing_claims:
        raise ValueError(f"impact report cites unknown claim ids: {missing_claims}")

    event = session.get(ChangeEvent, int(report.change_event_id))
    if event is None:
        raise ValueError(f"change event {report.change_event_id} not found")
    kind = event.kind or "revision"
    if report.kind != kind:
        raise ValueError(
            f"impact report kind {report.kind!r} does not match the event's {kind!r}"
        )
    if kind == "cross_document":
        _validate_cross_document(session, event, report)

    return report.model_dump()


def _document_id(session: Session, version_id: int | None) -> int | None:
    if version_id is None:
        return None
    version = session.get(DocumentVersion, int(version_id))
    return version.document_id if version is not None else None


def _validate_cross_document(
    session: Session, event: ChangeEvent, report: ImpactReport
) -> None:
    """A cross-document report must respect the persisted ordering, not invent one."""
    if report.source_pair is None:
        raise ValueError("a cross_document report must name its source_pair")
    recency = event.recency if isinstance(event.recency, dict) else {}
    basis = recency.get("basis")
    if report.source_pair.recency_basis != basis:
        raise ValueError(
            "source_pair.recency_basis must equal the persisted recency basis "
            f"({basis!r} != {report.source_pair.recency_basis!r})"
        )
    if report.source_pair.newer != event.new_version_id:
        raise ValueError("source_pair.newer must be the event's new_version_id")
    if report.source_pair.older != event.old_version_id:
        raise ValueError("source_pair.older must be the event's old_version_id")

    if basis == "none":
        if any(action.action == FLIP_ACTION for action in report.recommended_actions):
            raise ValueError(
                "no ordering exists: the report must not recommend replacing one value with the other"
            )
        if not report.unresolved_questions:
            raise ValueError("an unordered contradiction must carry unresolved_questions")

    older_document = _document_id(session, event.old_version_id)
    newer_document = _document_id(session, event.new_version_id)
    for entry in report.changed_values:
        seen: set[int | None] = set()
        for evidence_id in entry.evidence_ids:
            evidence = session.get(Evidence, int(evidence_id))
            if evidence is not None:
                seen.add(_document_id(session, evidence.document_version_id))
        if older_document not in seen or newer_document not in seen:
            raise ValueError(
                f"changed value {entry.field_key!r} must cite evidence from both documents"
            )
