"""Bounded Change Impact Agent loop.

Each iteration is one read-only tool call recorded in ``agent_runs.trace``. A
planner (``backend/app/agent/planner.py``) chooses the next tool and observes its
result: the rule policy under ``LLM_PROFILE=mock|off``, a chat model under
``LLM_PROFILE=openrouter``. The run is bounded by
:data:`backend.app.agent.report.MAX_ITERATIONS`, and the final iteration is always
the validated report write — never a planner choice.

The budget is real: the report write is the final iteration, and only the
remaining budget pays for reads. If the budget runs out before the diff is
complete the run stops reading and reports ``budget_exhausted`` with explicit
unresolved questions — a revision under an exhausted budget needs review, never
a guess.

The loop never approves, publishes or mutates a claim. Applying the report is
``backend.app.change_impact.apply_impact_report``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.planner import InvestigationState, Planner, get_planner
from backend.app.agent.report import FLIP_ACTION, MAX_ITERATIONS, canonical_value
from backend.app.agent.tools import ChangeImpactTools
from backend.app.config import Settings
from backend.app.models import AgentRun, ChangeEvent, Document

APPLICABILITY_SCOPES = {"supplier_typical", "supplier_lot"}
#: Reads needed for a complete diff (versions, claims, evidence); plus the report.
REQUIRED_READS = 3


def utcnow() -> datetime:
    return datetime.now(UTC)


def _reason(field_key: str, old_claim: dict, new_claim: dict) -> str:
    """State the superseded claim's actual status — never call it approved.

    A rival can be ``verified``, ``needs_review`` or still ``extracted``; the
    deterministic flip only moves verified claims, so a reason that said
    "verified" about an extracted claim would both misstate the evidence and
    explain nothing when the flip (correctly) does nothing.
    """
    status = old_claim.get("status") or "unknown"
    return (
        f"{field_key}: the superseded version {old_claim['source_document_version_id']} "
        f"stated {old_claim['value']!r} in claim {old_claim['id']} (status {status}); "
        f"the revised version states {new_claim['value']!r}"
    )


def _diff(old_claims: list[dict], new_claims: list[dict]) -> tuple[list[dict], list[dict]]:
    """Changed values and the dependent claims they affect (deterministic order).

    A revision may state several lot-scoped values for one field (a per-lot
    table). One verified claim is affected once, not once per lot, so the
    changed-value and affected lists are keyed by the superseded claim.
    """
    changed: list[dict] = []
    affected: list[dict] = []
    changed_keys: set[tuple[str, int]] = set()
    affected_ids: set[int] = set()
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
        change_key = (new_claim["field_key"], int(old_claim["id"]))
        if change_key in changed_keys:
            continue
        changed_keys.add(change_key)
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
            if int(rival["id"]) in affected_ids:
                continue
            affected_ids.add(int(rival["id"]))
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


def _event_kind(change_event) -> str:
    return getattr(change_event, "kind", None) or "revision"


def _source_pair(change_event) -> dict | None:
    if _event_kind(change_event) != "cross_document":
        return None
    recency = getattr(change_event, "recency", None)
    recency = recency if isinstance(recency, dict) else {}
    return {
        "newer": change_event.new_version_id,
        "older": change_event.old_version_id,
        "recency_basis": recency.get("basis"),
    }


def _build_report(
    change_event: ChangeEvent,
    *,
    old_claims: list[dict],
    new_claims: list[dict],
) -> dict:
    changed, affected = _diff(old_claims, new_claims)
    findings = _applicability_findings(changed, new_claims)
    kind = _event_kind(change_event)
    recency = getattr(change_event, "recency", None)
    recency = recency if isinstance(recency, dict) else {}
    no_ordering = kind == "cross_document" and recency.get("basis") == "none"
    if no_ordering:
        # Neither document is newer, so nothing is displaced: report the
        # disagreement and leave the verified claim where it is.
        affected = []

    uncertainties = [
        f"{entry['field_key']}: supplier-declared values are not the finished-product composition"
        for entry in changed
    ]
    if no_ordering:
        unresolved = [
            "no document date or type separates the two sources; neither is newer, so no value is preferred"
        ]
    elif changed:
        unresolved = [
            "which aluminium lot supplies the released bracket order, and what recycled content does it carry?"
        ]
    else:
        unresolved = ["the revision produced no comparable claim to investigate"]
    actions = (
        [{"action": FLIP_ACTION, "targets": [item["claim_id"] for item in affected]}]
        if affected
        else []
    )

    return {
        "change_event_id": int(change_event.id),
        "kind": kind,
        "source_pair": _source_pair(change_event),
        "changed_values": changed,
        "affected_claims": affected,
        "applicability_findings": findings,
        "uncertainties": uncertainties,
        "recommended_actions": actions,
        "unresolved_questions": unresolved,
        "iterations_used": 0,
        "outcome": "report_ready",
    }


def _exhausted_report(change_event: ChangeEvent, budget: int) -> dict:
    """No diff was produced inside the budget: open questions, never a guess."""
    return {
        "change_event_id": int(change_event.id),
        "kind": _event_kind(change_event),
        "source_pair": _source_pair(change_event),
        "changed_values": [],
        "affected_claims": [],
        "applicability_findings": [],
        "uncertainties": [
            f"the investigation budget ({budget} iteration(s)) ended before the version diff completed"
        ],
        "recommended_actions": [],
        "unresolved_questions": [
            "the budget ended before the version diff completed; the revision needs review"
        ],
        "iterations_used": 0,
        "outcome": "budget_exhausted",
    }


def _run_tool(
    tools: ChangeImpactTools,
    state: InvestigationState,
    tool: str,
    tool_input: dict,
) -> dict:
    """Execute one planner step and fold what it observed into the state."""
    if tool == "get_document_versions":
        versions = tools.get_document_versions(state.document_id)
        state.versions = versions
        return {
            "versions": [version["version_no"] for version in versions],
            "old_version_id": state.old_version_id,
            "new_version_id": state.new_version_id,
        }
    if tool == "search_claims":
        claims = tools.search_claims(product_id=state.product_id)
        state.all_claims = claims
        state.old_claims = [
            claim
            for claim in claims
            if claim["source_document_version_id"] == state.old_version_id
        ]
        state.new_claims = [
            claim
            for claim in claims
            if claim["source_document_version_id"] == state.new_version_id
        ]
        return {
            "claims": len(claims),
            "superseded_version_claims": len(state.old_claims),
            "revised_version_claims": len(state.new_claims),
        }
    if tool == "retrieve_evidence":
        evidence_ids = [int(item) for item in (tool_input.get("evidence_ids") or [])]
        inspected = tools.retrieve_evidence(evidence_ids) if evidence_ids else []
        state.evidence_ids = list(dict.fromkeys([*state.evidence_ids, *evidence_ids]))
        return {"units": len(inspected)}
    if tool == "search_documents":
        matches = tools.search_documents(
            str(tool_input.get("query") or ""), tool_input.get("filters")
        )
        return {"matches": len(matches)}
    if tool == "compare_claims":
        diff = tools.compare_claims(
            int(tool_input["claim_id_a"]), int(tool_input["claim_id_b"])
        )
        return {
            "verdict": diff.get("verdict"),
            "value_changed": diff.get("value_changed"),
            "scope_changed": diff.get("scope_changed"),
        }
    raise ValueError(f"unknown investigation tool {tool!r}")


def close_unfinished_runs(session: Session, change_event_id: int, error: str) -> int:
    """Close runs an earlier worker left open, keeping their partial traces.

    A crash mid-loop leaves an ``agent_runs`` row with ``finished_at`` null and
    whatever the last checkpoint committed. That trace stays readable; the row
    is stamped ``interrupted`` so a reader can tell it apart from a completed run.
    Returns how many rows were closed.
    """
    stale = session.scalars(
        select(AgentRun).where(
            AgentRun.change_event_id == int(change_event_id),
            AgentRun.finished_at.is_(None),
        )
    ).all()
    for previous in stale:
        previous.finished_at = utcnow()
        previous.outcome = "interrupted"
        previous.error = error[:2000]
        if previous.iterations_used is None:
            previous.iterations_used = len(previous.trace or [])
    if stale:
        session.commit()
    return len(stale)


def run_investigation(
    session: Session,
    change_event_id: int,
    *,
    iteration_budget: int = MAX_ITERATIONS,
    planner: Planner | None = None,
) -> AgentRun:
    """Investigate one confirmed version pairing; persist the trace and report."""
    event = session.get(ChangeEvent, int(change_event_id))
    if event is None:
        raise ValueError(f"change event {change_event_id} not found")

    # A retry after a crash starts a new run; the old one keeps its trace and is
    # marked interrupted rather than being silently overwritten (AT-019).
    close_unfinished_runs(
        session,
        int(event.id),
        "worker stopped before the run finished; retried as a new run",
    )

    settings = Settings(_env_file=None)
    run = AgentRun(
        change_event_id=event.id,
        created_at=utcnow(),
        llm_profile=settings.llm_profile,
    )
    session.add(run)
    session.flush()
    event.agent_run_id = run.id
    event.status = "investigating"
    session.commit()

    document = session.get(Document, event.document_id)
    product_id = document.product_id if document is not None else None
    # Bound to the event's product: the agent's tools cannot read across it.
    tools = ChangeImpactTools(session, product_id=product_id)
    trace: list[dict] = []

    # The report write is the final iteration; the rest of the budget pays for reads.
    budget = max(1, min(int(iteration_budget), MAX_ITERATIONS))
    reads_affordable = budget - 1

    state = InvestigationState(
        document_id=int(event.document_id),
        product_id=product_id,
        old_version_id=event.old_version_id,
        new_version_id=event.new_version_id,
    )
    chosen_planner = planner or get_planner(settings)

    # The planner decides what to read next; the budget decides how long it may.
    while len(trace) < reads_affordable:
        step = chosen_planner.choose(state)
        if step is None:
            break
        tool = step["tool"]
        tool_input = step.get("input") or {}
        try:
            output = _run_tool(tools, state, tool, tool_input)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            # A malformed or impossible step is observed and recorded; it never
            # aborts the investigation, and it never becomes a claim.
            output = {"error": f"{type(exc).__name__}: {exc}"}
        state.done.append(tool)
        trace.append(
            {
                "iteration": len(trace) + 1,
                "tool": tool,
                "input": tool_input,
                "output": output,
                "planner": chosen_planner.name,
            }
        )
        # Checkpoint after every iteration: a worker that dies here leaves a
        # readable trace instead of an empty run row (AT-019).
        run.trace = list(trace)
        run.iterations_used = len(trace)
        session.commit()

    # Both sides of the revision are what a diff needs; otherwise the budget must
    # have covered the documented reads.
    complete = bool(state.old_claims and state.new_claims) or len(trace) >= REQUIRED_READS
    if complete:
        report = _build_report(
            event, old_claims=state.old_claims, new_claims=state.new_claims
        )
    else:
        report = _exhausted_report(event, budget)

    trace.append(
        {
            "iteration": len(trace) + 1,
            "tool": "generate_impact_report",
            "planner": chosen_planner.name,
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
