"""Shared helpers for the Phase 5 (Change Impact Agent) suites.

These encode the contract from ``specs/autonomous-change-impact-agent.md``,
``specs/document-ingestion.md`` ("Upload & immutable versioning") and
``specs/api-specification.md`` (change-event endpoints). They are written against
behaviour that does not exist yet — this branch is the red baseline
(``docs/decisions-log.md`` D-018): the version-pairing upload path,
``backend/app/agent/`` and the deterministic flip service
(``backend/app/change_impact.py``) all land after these tests.
"""

from __future__ import annotations

import json
import time

from tests.extraction_helpers import (
    claims,
    connect,
    create_product,
    process,
    upload,
    value_text,
    wait_for_versions,
)
from tests.review_helpers import approve

# The six tools in ``specs/autonomous-change-impact-agent.md`` and nothing else.
TOOL_NAMES = frozenset(
    {
        "search_documents",
        "get_document_versions",
        "search_claims",
        "retrieve_evidence",
        "compare_claims",
        "generate_impact_report",
    }
)
# V0 investigation budget (spec: "≤6 investigation iterations").
MAX_ITERATIONS = 6
# Recommended action that the deterministic service acts on.
FLIP_ACTION = "flip_to_needs_review"


def rows(sql: str, params: tuple = ()) -> list[dict]:
    connection = connect()
    try:
        return [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()


def decode(value):
    """SQLite hands JSON columns back as text; give tests the Python value."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def document_id_of(entry: dict) -> int:
    """``matched_documents`` entries may label the id either way."""
    value = entry.get("document_id", entry.get("id"))
    assert value is not None, entry
    return int(value)


def probe_upload(client, path, product_id: int):
    """Upload a changed file without declaring it a revision; returns the raw response."""
    return client.post(
        "/api/documents/upload",
        files={"file": (path.name, path.read_bytes())},
        data={"product_id": str(product_id)},
    )


def confirm_new_version(client, path, product_id: int, logical_document_id: int) -> dict:
    """Human confirmation: the only path that pairs a new version."""
    response = client.post(
        "/api/documents/upload",
        files={"file": (path.name, path.read_bytes())},
        data={
            "product_id": str(product_id),
            "same_logical_document_id": str(logical_document_id),
            "confirm_as_new_version": "true",
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {"document_id": int(body["document_id"]), "version_id": int(body["version_id"])}


def versions_for_document(document_id: int) -> list[dict]:
    return rows(
        "SELECT id, version_no, sha256, ingest_status FROM document_versions "
        "WHERE document_id = ? ORDER BY version_no",
        (document_id,),
    )


def version_row(version_id: int) -> dict:
    found = rows("SELECT * FROM document_versions WHERE id = ?", (version_id,))
    assert found, f"document version {version_id} not found"
    return found[0]


def change_event_rows() -> list[dict]:
    found = rows("SELECT * FROM change_events ORDER BY id")
    for row in found:
        row["impact_report"] = decode(row["impact_report"])
        row["affected_claim_ids"] = decode(row["affected_claim_ids"])
    return found


def change_event_row(change_event_id: int) -> dict:
    found = rows("SELECT * FROM change_events WHERE id = ?", (change_event_id,))
    assert found, f"change event {change_event_id} not found"
    row = found[0]
    row["impact_report"] = decode(row["impact_report"])
    row["affected_claim_ids"] = decode(row["affected_claim_ids"])
    return row


def agent_run_row(change_event_id: int) -> dict:
    found = rows(
        "SELECT * FROM agent_runs WHERE change_event_id = ? ORDER BY id DESC",
        (change_event_id,),
    )
    assert found, f"no agent_run row for change event {change_event_id}"
    row = found[0]
    row["trace"] = decode(row["trace"])
    return row


def evidence_row(evidence_id: int) -> dict:
    found = rows("SELECT * FROM evidence WHERE id = ?", (evidence_id,))
    assert found, f"evidence unit {evidence_id} not found"
    row = found[0]
    row["locator"] = decode(row["locator"])
    return row


def evidence_ids_for_version(version_id: int) -> list[int]:
    return [
        int(row["id"])
        for row in rows(
            "SELECT id FROM evidence WHERE document_version_id = ? ORDER BY id",
            (version_id,),
        )
    ]


def wait_for_claim(
    client,
    product_id: int,
    *,
    field_key: str | None = None,
    version_id: int | None = None,
    token: str | None = None,
    timeout: float = 120.0,
) -> dict:
    """Poll the claims list until the expected candidate claim shows up."""
    deadline = time.monotonic() + timeout
    seen: list[dict] = []
    while time.monotonic() < deadline:
        seen = claims(client, product_id)
        for claim in seen:
            if field_key is not None and claim.get("field_key") != field_key:
                continue
            if version_id is not None and claim.get("source_document_version_id") != version_id:
                continue
            if token is not None and token not in value_text(claim):
                continue
            return claim
        time.sleep(0.05)
    raise AssertionError(
        "no claim matched field_key=%r version_id=%r token=%r; saw %r"
        % (
            field_key,
            version_id,
            token,
            [(claim.get("field_key"), value_text(claim)) for claim in seen],
        )
    )


def run_investigation(
    client,
    change_event_id: int,
    *,
    iteration_budget: int | None = None,
    planner=None,
):
    """Run the bounded agent loop; returns the ``agent_runs`` row it persisted."""
    from backend.app.agent.graph import run_investigation as _run

    session = client.app.state.session_factory()
    try:
        kwargs = {}
        if iteration_budget is not None:
            kwargs["iteration_budget"] = iteration_budget
        if planner is not None:
            kwargs["planner"] = planner
        _run(session, change_event_id, **kwargs)
    finally:
        session.close()
    return agent_run_row(change_event_id)


def apply_impact_report(client, change_event_id: int) -> list[int]:
    """The deterministic service — not the agent — applies the recommendation."""
    from backend.app.change_impact import apply_impact_report as _apply

    session = client.app.state.session_factory()
    try:
        return [int(claim_id) for claim_id in _apply(session, change_event_id)]
    finally:
        session.close()


def open_tools(client):
    """Return ``(ChangeImpactTools, session)``; the caller closes the session."""
    from backend.app.agent.tools import ChangeImpactTools

    session = client.app.state.session_factory()
    return ChangeImpactTools(session), session


def build_version_change(client, fixture_dir) -> dict:
    """Approved v1 declaration → confirmed v2 revision → one pending change event.

    Returns the ids the AT-007..AT-012 assertions need. The verified v1 claim is
    the dependent claim the agent must find: it was approved against the document
    version the revision supersedes.
    """
    from tests.fixtures.make_fixtures import make_all, make_supplier_declaration_v2_pdf

    make_all(fixture_dir)
    v2_path = make_supplier_declaration_v2_pdf(fixture_dir)

    product_id = create_product()
    upload(client, fixture_dir / "product_spec_sheet.pdf", product_id)
    v1 = upload(client, fixture_dir / "supplier_declaration_v1.pdf", product_id)
    queued = process(client, product_id)
    wait_for_versions(client, queued)

    v1_claim = wait_for_claim(client, product_id, field_key="recycled_content", token="35")
    assert approve(client, v1_claim["id"])["status"] == "verified"

    probe = probe_upload(client, v2_path, product_id)
    assert probe.status_code == 200, probe.text
    assert probe.json().get("result") == "needs_confirmation", probe.text

    v2 = confirm_new_version(client, v2_path, product_id, v1["document_id"])
    queued = process(client, product_id)
    wait_for_versions(client, queued)
    v2_claim = wait_for_claim(client, product_id, version_id=v2["version_id"], token="20")

    events = change_event_rows()
    assert len(events) == 1, (
        "confirming a new version must create exactly one change event; got %r" % (events,)
    )
    return {
        "product_id": product_id,
        "document_id": v1["document_id"],
        "v1_version_id": v1["version_id"],
        "v2_version_id": v2["version_id"],
        "claim_id": int(v1_claim["id"]),
        "v2_claim_id": int(v2_claim["id"]),
        "change_event_id": int(events[0]["id"]),
        "fixture_dir": fixture_dir,
    }


def sample_report(scenario: dict) -> dict:
    """A schema-valid impact report citing rows that exist, for tool-level tests."""
    v1_evidence = evidence_ids_for_version(scenario["v1_version_id"])[0]
    v2_evidence = evidence_ids_for_version(scenario["v2_version_id"])[0]
    claim_id = scenario["claim_id"]
    return {
        "change_event_id": scenario["change_event_id"],
        "changed_values": [
            {
                "field_key": "recycled_content",
                "old": "35 % (supplier_typical, declaration v1)",
                "new": "20 % (supplier_typical, declaration v2)",
                "evidence_ids": [v1_evidence, v2_evidence],
            }
        ],
        "affected_claims": [
            {
                "claim_id": claim_id,
                "field_key": "recycled_content",
                "severity": "high",
                "reason": "approved against the superseded declaration v1",
                "evidence_ids": [v1_evidence],
            }
        ],
        "applicability_findings": [
            {
                "question": "does a supplier-typical recycled content support the product-level assertion?",
                "status": "unresolved",
                "evidence_ids": [v2_evidence],
            }
        ],
        "uncertainties": ["supplier typical value is not the finished-product composition"],
        "recommended_actions": [{"action": FLIP_ACTION, "targets": [claim_id]}],
        "unresolved_questions": ["which lot supplies the released order?"],
        "iterations_used": 3,
        "outcome": "report_ready",
    }
