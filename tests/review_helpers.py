"""Shared helpers for the Phase 4 (review, passport, QR) suites.

These encode the API contract from ``specs/api-specification.md`` and
``specs/claim-lifecycle.md``. They are written against endpoints that do not
exist yet — this branch is the red baseline (``docs/decisions-log.md`` D-016).
"""

from __future__ import annotations

import json

from tests.extraction_helpers import connect


def manual_claim(
    client,
    product_id: int,
    field_key: str,
    value,
    *,
    scope: str = "product_level",
    evidence_id: int | None = None,
) -> dict:
    payload = {
        "product_id": product_id,
        "field_key": field_key,
        "value": value,
        "evidence_scope": scope,
    }
    if evidence_id is not None:
        payload["evidence_id"] = evidence_id
    response = client.post("/api/claims", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def approve(client, claim_id: int, *, actor: str = "operator") -> dict:
    response = client.post(
        f"/api/claims/{claim_id}/approve", json={"actor": actor}
    )
    assert response.status_code == 200, response.text
    return response.json()


def reject(client, claim_id: int, reason: str, *, actor: str = "operator") -> dict:
    response = client.post(
        f"/api/claims/{claim_id}/reject", json={"reason": reason, "actor": actor}
    )
    assert response.status_code == 200, response.text
    return response.json()


def edit(client, claim_id: int, value, *, actor: str = "operator") -> dict:
    response = client.post(
        f"/api/claims/{claim_id}/edit", json={"value": value, "actor": actor}
    )
    assert response.status_code == 200, response.text
    return response.json()


def publish(client, product_id: int, *, actor: str = "operator"):
    """Return the raw response: the gate-failure case is asserted by callers."""
    return client.post(
        f"/api/products/{product_id}/passport/publish", json={"actor": actor}
    )


def resolve_conflict(
    client,
    conflict_id: int,
    approved_claim_id: int,
    rejected_claim_ids: list[int],
    reason: str,
) -> dict:
    response = client.post(
        f"/api/claim-conflicts/{conflict_id}/resolve",
        json={
            "approved_claim_id": approved_claim_id,
            "rejected_claim_ids": rejected_claim_ids,
            "operator_reason": reason,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def product_summary(client, product_id: int) -> dict:
    response = client.get(f"/api/products/{product_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _rows(sql: str, params: tuple = ()) -> list[dict]:
    connection = connect()
    try:
        return [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()


def _decode(value):
    """SQLite stores JSON columns as text; hand tests the Python value."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def claim_row(claim_id: int) -> dict:
    rows = _rows("SELECT * FROM claims WHERE id = ?", (claim_id,))
    assert rows, f"claim {claim_id} not found"
    row = rows[0]
    row["value"] = _decode(row["value"])
    row["extraction_meta"] = _decode(row["extraction_meta"])
    return row


def status_history(claim_id: int) -> list[dict]:
    rows = _rows(
        "SELECT from_status, to_status, reason FROM claim_status_history "
        "WHERE claim_id = ? ORDER BY id",
        (claim_id,),
    )
    history = []
    for row in rows:
        reason = row["reason"]
        if isinstance(reason, str):
            reason = json.loads(reason)
        history.append(
            {
                "from": row["from_status"],
                "to": row["to_status"],
                "reason": reason or {},
            }
        )
    return history


def conflict_row(conflict_id: int) -> dict:
    rows = _rows("SELECT * FROM claim_conflicts WHERE id = ?", (conflict_id,))
    assert rows, f"conflict {conflict_id} not found"
    row = rows[0]
    row["claim_ids"] = _decode(row["claim_ids"])
    row["resolution"] = _decode(row["resolution"])
    return row


def conflict_ids() -> list[int]:
    return [int(row["id"]) for row in _rows("SELECT id FROM claim_conflicts")]


def passport_rows(product_id: int) -> list[dict]:
    return _rows(
        "SELECT id, public_id, version_no, payload FROM passport_versions "
        "WHERE product_id = ? ORDER BY version_no",
        (product_id,),
    )
