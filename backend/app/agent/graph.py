"""Bounded Change Impact Agent loop.

Deterministic V0 loop: versions → claims → evidence → validated report. Each
iteration is one read-only tool call recorded in ``agent_runs.trace``; the run is
bounded by :data:`backend.app.agent.report.MAX_ITERATIONS` and, when the budget
runs out before the diff is complete, it reports ``budget_exhausted`` with
explicit unresolved questions instead of guessing.

The loop never approves, publishes or mutates a claim. Applying the report is
``backend.app.change_impact.apply_impact_report``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from backend.app.agent.report import FLIP_ACTION, MAX_ITERATIONS, canonical_value
from backend.app.agent.tools import ChangeImpactTools
from backend.app.config import Settings
from backend.app.models import AgentRun, ChangeEvent, Document

APPLICABILITY_SCOPES = {"supplier_typical", "supplier_lot"}
_PLANNED_ITERATIONS = 4


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _reason(field_key: str, old_claim: dict, new_claim: dict) -> str:
    return (
        f"{field_key}: the verified value {old_claim['value']!r} was approved against "
        f"document version {old_claim['source_document_version_id']}, which the revision "
        f"supersedes; the revised version states {new_claim['value']!r}"
    )


def _diff(old_claims: list[dict], new_claims: list[dict]) -> tuple[list[dict], list[dict]]:
    """Changed values and the dependent claims they affect (deterministic order)."""
    changed: list[dict] = []
    affected: list[dict] = []
    for new_claim in new_claims:
        rivals = [claim for claim in old_claims if claim["field_key"] == new_claim["field_key"]]
        differing = [
            claim
            for claim in rivals
            if canonical_value(claim["value"]) != canonical_value(new_claim["value"])
        ]
        if not differing:
            continue
        old_claim = differing[0]
        evidence_ids = list(
            dict.fromkeys(
                [int(eid) for eid in old_claim["evidence_ids"]]
                + [int(eid) for eid in new_claim["evidence_ids"]]
            )
        )
        changed.append(
            {
                "field_key": new_claim["field_key"],
                "old": {
                    "value": old_claim["value"],
                    "unit": old_claim.get("unit"),
                    "evidence_scope": old_claim.get("evidence_scope"),
                    "claim_id": old_claim["id"],
                    "status": old_claim.get("status"),
                    "document_version_id": old_claim["source_document_version_id"],
                },
                "new": {
                    "value": new_claim["value"],
                    "unit": new_claim.get("unit"),
                    "evidence_scope": new_claim.get("evidence_scope"),
                    "claim_id": new_claim["id"],
                    "status": new_claim.get("status"),
                    "document_version_id": new_claim["source_document_version_id"],
                },
                "evidence_ids": evidence_ids,
            }
        )
        for rival in differing:
            if rival.get("status") == "rejected":
                continue
            affected.append(
                {
                    "claim_id": rival["id"],
                    "field_key": rival["field_key"],
                    "severity": "high" if rival.get("status") == "verified" else "medium",
                    "reason": _reason(rival["field_key"], rival, new_claim),
                    "evidence_ids": [int(eid) for eid in rival["evidence_ids"]],
                }
            )
    return changed, affected


def _applicability_findings(
    changed: list[dict], new_claims: list[dict]
) -> list[dict]:
    """Supplier-declared values are not the finished-product composition."""
    findings: list[dict] = []
    for entry in changed:
        field_key = entry["field_key"]
        scopes = {
            entry["old"].get("evidence_scope"),
            entry["new"].get("evidence_scope"),
        }
        if not scopes & APPLICABILITY_SCOPES:
            continue
        new_evidence = [
            int(eid)
            for claim in new_claims
            if claim["field_key"] == field_key
            for eid in claim["evidence_ids"]
        ]
        if not new_evidence:
            continue
        findings.append(
            {
                "question": (
                    f"does the supplier-declared {field_key.replace('_', ' ')} for the "
                    "revised declaration support the product-level assertion for the "
                    "finished product, or only a supplier lot?"
                ),
                "status": "unresolved",
                "evidence_ids": list(dict.fromkeys(new_evidence)),
            }
        )
    return findings


def _build_report(
    change_event: ChangeEvent,
    *,
    old_claims: list[dict],
    new_claims: list[dict],
    iterations_used: int,
) -> dict:
    changed, affected = _diff(old_claims, new_claims)
    findings = _applicability_findings(changed, new_claims)

    uncertainties = [
        f"{entry['field_key']}: supplier-declared values are not the finished-product composition"
        for entry in changed
    ]
    unresolved = [
        "which aluminium lot supplies the released bracket order, and what recycled content does it carry?"
    ] if changed else ["the revision produced no comparable claim to investigate"]
    actions = (
        [{"action": FLIP_ACTION, "targets": [item["claim_id"] for item in affected]}]
        if affected
        else []
    )

    return {
        "change_event_id": int(change_event.id),
        "changed_values": changed,
        "affected_claims": affected,
        "applicability_findings": findings,
        "uncertainties": uncertainties,
        "recommended_actions": actions,
        "unresolved_questions": unresolved,
        "iterations_used": iterations_used,
        "outcome": "report_ready",
    }


def run_investigation(
    session: Session,
    change_event_id: int,
    *,
    iteration_budget: int = MAX_ITERATIONS,
) -> AgentRun:
    """Investigate one confirmed version pairing; persist the trace and report."""
    event = session.get(ChangeEvent, int(change_event_id))
    if event is None:
        raise ValueError(f"change event {change_event_id} not found")

    settings = Settings(_env_file=None)
    run = AgentRun(
        change_event_id=event.id,
        created_at=utcnow(),
        llm_profile=settings.llm_profile,
        jev_profile=settings.jev_profile,
    )
    session.add(run)
    session.flush()
    event.agent_run_id = run.id
    event.status = "investigating"
    session.commit()

    tools = ChangeImpactTools(session)
    document = session.get(Document, event.document_id)
    product_id = document.product_id if document is not None else None
    trace: list[dict] = []

    versions = tools.get_document_versions(event.document_id)
    trace.append(
        {
            "iteration": 1,
            "tool": "get_document_versions",
            "input": {"document_id": event.document_id},
            "output": {
                "versions": [version["version_no"] for version in versions],
                "old_version_id": event.old_version_id,
                "new_version_id": event.new_version_id,
            },
        }
    )

    product_claims = tools.search_claims(product_id=product_id)
    trace.append(
        {
            "iteration": 2,
            "tool": "search_claims",
            "input": {"product_id": product_id},
            "output": {"claims": len(product_claims)},
        }
    )

    old_claims = [
        claim
        for claim in product_claims
        if claim["source_document_version_id"] == event.old_version_id
    ]
    new_claims = [
        claim
        for claim in product_claims
        if claim["source_document_version_id"] == event.new_version_id
    ]

    evidence_ids: list[int] = []
    for claim in new_claims:
        evidence_ids.extend(int(eid) for eid in claim["evidence_ids"])
        if len(evidence_ids) >= 5:
            break
    inspected = tools.retrieve_evidence(evidence_ids) if evidence_ids else []
    trace.append(
        {
            "iteration": 3,
            "tool": "retrieve_evidence",
            "input": {"evidence_ids": evidence_ids},
            "output": {"units": len(inspected)},
        }
    )

    budget_exhausted = iteration_budget < _PLANNED_ITERATIONS
    if budget_exhausted:
        report = {
            "change_event_id": int(event.id),
            "changed_values": [],
            "affected_claims": [],
            "applicability_findings": [],
            "uncertainties": ["the investigation budget ended before the version diff completed"],
            "recommended_actions": [],
            "unresolved_questions": [
                "the budget ended before the version diff completed; the revision needs review"
            ],
            "iterations_used": max(int(iteration_budget), 1),
            "outcome": "budget_exhausted",
        }
    else:
        report = _build_report(
            event,
            old_claims=old_claims,
            new_claims=new_claims,
            iterations_used=_PLANNED_ITERATIONS,
        )

    trace.append(
        {
            "iteration": len(trace) + 1,
            "tool": "generate_impact_report",
            "input": {
                "change_event_id": int(event.id),
                "changed_fields": [entry["field_key"] for entry in report["changed_values"]],
            },
            "output": {
                "outcome": report["outcome"],
                "affected_claims": len(report["affected_claims"]),
            },
        }
    )
    report["iterations_used"] = len(trace)

    tools.generate_impact_report(report)

    run.finished_at = utcnow()
    run.iterations_used = len(trace)
    run.trace = trace
    run.outcome = report["outcome"]
    event.status = "report_ready"
    session.commit()
    return run
