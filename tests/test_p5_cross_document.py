"""Cross-document change events — AT-033 and AT-034 (D-048 / D-048 addendum).

Red baseline: ``POST /api/change-events``, ``change_events.kind``/``recency``/
``resolution``, the cross-document agent path and
``POST /api/change-events/{id}/resolve`` do not exist yet, so both tests fail
until the implementation lands. They pin the contract in
``specs/requirements.md`` (R22, AT-033/AT-034),
``specs/autonomous-change-impact-agent.md`` and ``specs/claim-lifecycle.md``:

* a deterministically newer *different* document flips the older **verified**
  claim and nothing else; adoption is approve-the-newer-claim + reject-the-old,
  never ``override`` (which would keep the old document's provenance);
* with no determinable recency nothing is called newer: the report has no flip
  target, ``apply`` flips nothing, and the only closure is the human
  acknowledgement route with a required reason — which must work even though no
  ``claim_conflicts`` row exists, because a conflict is never guaranteed.
"""

from __future__ import annotations

from backend.app.change_detection import (
    auto_open_cross_document_events,
    compute_recency,
)
from tests.change_helpers import (
    FLIP_ACTION,
    build_version_change,
    evidence_ids_for_version,
    wait_for_claim,
)
from tests.extraction_helpers import (
    connect,
    create_product,
    make_client,
    process,
    upload,
    wait_for_versions,
)
from tests.fixtures.make_fixtures import (
    make_all,
    make_supplier_declaration_v1_pdf,
    make_supplier_declaration_v2_pdf,
)
from tests.review_helpers import approve, claim_row, manual_claim, publish, reject

OTHER_BLOCK_FIELDS = {
    "product_name": "TIG-welded aluminium sensor bracket",
    "net_mass_kg": "1.42",
    "country_of_manufacture": "Canada",
}


def _sql(statement: str, params: tuple = ()) -> None:
    connection = connect()
    try:
        connection.execute(statement, params)
        connection.commit()
    finally:
        connection.close()


def _rows(statement: str, params: tuple = ()) -> list[dict]:
    connection = connect()
    try:
        return [dict(row) for row in connection.execute(statement, params).fetchall()]
    finally:
        connection.close()


def _documents(client) -> list[dict]:
    response = client.get("/api/documents")
    assert response.status_code == 200, response.text
    return response.json()["documents"]


def _title_of(client, document_id: int) -> str:
    document = next(item for item in _documents(client) if item["id"] == document_id)
    return document["title"]


def _pair(client, fixture_dir) -> dict:
    """Two different declarations for one product: 35 % (v1) vs 20 % (v2).

    They are uploaded as separate documents (their titles differ), so this is
    the cross-document shape — no version pairing, no revision.
    """
    make_all(fixture_dir)
    v1_path = make_supplier_declaration_v1_pdf(fixture_dir)
    v2_path = make_supplier_declaration_v2_pdf(fixture_dir)
    # v2 is written with v1's filename for the revision suite; upload it under a
    # different name so the title does not match and it becomes a new document.
    cross_copy = fixture_dir / "supplier_declaration_2026_05.pdf"
    cross_copy.write_bytes(v2_path.read_bytes())

    product_id = create_product()
    older = upload(client, v1_path, product_id)
    newer = upload(client, cross_copy, product_id)
    queued = process(client, product_id)
    wait_for_versions(client, queued)

    older_claim = wait_for_claim(
        client,
        product_id,
        field_key="recycled_content",
        version_id=older["version_id"],
        token="35",
    )
    newer_claim = wait_for_claim(
        client,
        product_id,
        field_key="recycled_content",
        version_id=newer["version_id"],
        token="20",
    )
    return {
        "product_id": product_id,
        "older_document_id": older["document_id"],
        "older_version_id": older["version_id"],
        "newer_document_id": newer["document_id"],
        "newer_version_id": newer["version_id"],
        "older_claim_id": int(older_claim["id"]),
        "newer_claim_id": int(newer_claim["id"]),
    }


def _set_document_date(version_id: int, value: str | None) -> None:
    _sql(
        "UPDATE document_versions SET doc_creation_date = ?, doc_received_date = NULL "
        "WHERE id = ?",
        (value, version_id),
    )


def _set_same_ingest_day(first: int, second: int) -> None:
    """Same calendar day, different clocks: arrival order must not decide."""
    _sql(
        "UPDATE document_versions SET uploaded_at = ? WHERE id = ?",
        ("2026-06-01T08:15:00", first),
    )
    _sql(
        "UPDATE document_versions SET uploaded_at = ? WHERE id = ?",
        ("2026-06-01T17:45:00", second),
    )


def _bind_claim_to_version(claim_id: int, version_id: int) -> None:
    _sql(
        "UPDATE claims SET source_document_version_id = ? WHERE id = ?",
        (version_id, claim_id),
    )


def _force_same_document_type(scenario: dict) -> None:
    """Same reliability rank, so the ladder cannot fall through to a type tie-break."""
    document_ids = (scenario["older_document_id"], scenario["newer_document_id"])
    claim_ids = (scenario["older_claim_id"], scenario["newer_claim_id"])
    _sql(
        "UPDATE documents SET doc_type = 'supplier_declaration' WHERE id IN (?, ?)",
        document_ids,
    )
    _sql(
        "UPDATE claims SET extraction_meta = json_set("
        "COALESCE(extraction_meta, '{}'), '$.doc_type', 'supplier_declaration') "
        "WHERE id IN (?, ?)",
        claim_ids,
    )


def _conflict_count(product_id: int) -> int:
    found = _rows("SELECT id FROM claim_conflicts WHERE product_id = ?", (product_id,))
    return len(found)


def _decisions(product_id: int) -> list[str]:
    return [
        row["decision"]
        for row in _rows(
            "SELECT decision FROM approval_records WHERE product_id = ?", (product_id,)
        )
    ]


def _open_event(client, scenario: dict) -> dict:
    response = client.post(
        "/api/change-events",
        json={
            "product_id": scenario["product_id"],
            "field_key": "recycled_content",
            "claim_ids": [scenario["newer_claim_id"], scenario["older_claim_id"]],
            "actor": "operator",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_at033_cross_document_newer_source_flips_older_verified_claim(isolated_env):
    with make_client() as client:
        scenario = _pair(client, isolated_env / "fixtures")
        _set_document_date(scenario["older_version_id"], "2026-03-01")
        _set_document_date(scenario["newer_version_id"], "2026-05-24")
        _force_same_document_type(scenario)
        approve(client, scenario["older_claim_id"])

        created = _open_event(client, scenario)
        event_id = int(created["change_event_id"])
        assert created["kind"] == "cross_document"
        recency = created["recency"]
        assert recency["basis"] == "document_date", recency
        assert recency["newer_version_id"] == scenario["newer_version_id"], recency
        assert recency["older_version_id"] == scenario["older_version_id"], recency

        investigated = client.post(f"/api/change-events/{event_id}/investigate")
        assert investigated.status_code == 200, investigated.text

        detail = client.get(f"/api/change-events/{event_id}").json()
        assert detail["status"] == "report_ready"
        report = detail["impact_report"]
        assert report["kind"] == "cross_document"
        assert report["source_pair"]["recency_basis"] == "document_date"
        cited = {
            int(evidence_id)
            for changed in report["changed_values"]
            for evidence_id in changed["evidence_ids"]
        }
        assert cited & set(evidence_ids_for_version(scenario["older_version_id"]))
        assert cited & set(evidence_ids_for_version(scenario["newer_version_id"])), (
            "a cross-document report must cite both documents"
        )

        applied = client.post(f"/api/change-events/{event_id}/apply")
        assert applied.status_code == 200, applied.text
        assert applied.json()["flipped_claim_ids"] == [scenario["older_claim_id"]]
        assert claim_row(scenario["older_claim_id"])["status"] == "needs_review"
        assert claim_row(scenario["newer_claim_id"])["status"] != "verified", (
            "a newer document proposes; it never verifies"
        )
        assert client.get(f"/api/change-events/{event_id}").json()["status"] == "report_ready", (
            "flipping the old claim is not the operator's decision"
        )

        # Adoption: approve the newer document's own claim, reject the superseded one.
        approve(client, scenario["newer_claim_id"])
        reject(client, scenario["older_claim_id"], "superseded by the 2026-05-24 declaration")

        resolved = client.get(f"/api/change-events/{event_id}").json()
        assert resolved["status"] == "resolved", resolved
        assert resolved["resolved_at"]

        older_row = claim_row(scenario["older_claim_id"])
        newer_row = claim_row(scenario["newer_claim_id"])
        assert older_row["source_document_version_id"] == scenario["older_version_id"], (
            "the superseded claim keeps its own provenance"
        )
        assert newer_row["source_document_version_id"] == scenario["newer_version_id"], (
            "the adopted value is the newer document's own claim"
        )
        assert "override" not in _decisions(scenario["product_id"]), (
            "adoption is a claim decision, never an override of the older claim"
        )

        for field_key, value in OTHER_BLOCK_FIELDS.items():
            approve(client, manual_claim(client, scenario["product_id"], field_key, value)["id"])
        published = publish(client, scenario["product_id"])
        assert published.status_code == 201, published.text
        public = client.get(f"/api/passport/{published.json()['public_id']}").json()
        titles = [source["title"] for source in public["sources"]["recycled_content"]]
        assert _title_of(client, scenario["newer_document_id"]) in titles, titles
        assert _title_of(client, scenario["older_document_id"]) not in titles, titles


def test_ingestion_opens_a_cross_document_event_for_a_verified_claim(isolated_env):
    """Bounded automatic opening: only a disagreement with a verified claim qualifies."""
    with make_client() as client:
        fixture_dir = isolated_env / "fixtures"
        make_all(fixture_dir)
        v1_path = make_supplier_declaration_v1_pdf(fixture_dir)
        v2_path = make_supplier_declaration_v2_pdf(fixture_dir)
        cross_copy = fixture_dir / "supplier_declaration_2026_05.pdf"
        cross_copy.write_bytes(v2_path.read_bytes())

        product_id = create_product()
        older = upload(client, v1_path, product_id)
        _set_document_date(older["version_id"], "2026-03-01")
        wait_for_versions(client, process(client, product_id))
        older_claim = wait_for_claim(
            client,
            product_id,
            field_key="recycled_content",
            version_id=older["version_id"],
            token="35",
        )
        approve(client, older_claim["id"])

        newer = upload(client, cross_copy, product_id)
        _set_document_date(newer["version_id"], "2026-05-24")
        wait_for_versions(client, process(client, product_id))

        events = client.get(f"/api/change-events?product_id={product_id}").json()
        opened = events["change_events"]
        assert len(opened) == 1, opened
        event = opened[0]
        assert event["kind"] == "cross_document"
        assert event["recency"]["basis"] == "document_date"
        assert event["old_version_id"] == older["version_id"]
        assert event["new_version_id"] == newer["version_id"]
        assert event["status"] == "pending_confirmation"

        newer_claim = wait_for_claim(
            client,
            product_id,
            field_key="recycled_content",
            version_id=newer["version_id"],
            token="20",
        )
        assert claim_row(newer_claim["id"])["status"] != "verified", (
            "ingestion never verifies the challenger"
        )
        assert claim_row(older_claim["id"])["status"] == "verified", (
            "opening an event is not the deterministic flip; only apply moves a claim"
        )


def test_recency_compares_calendar_days_not_timestamps(isolated_env):
    """Same-day ingest is not an ordering; the next day is (upload_date)."""
    with make_client() as client:
        scenario = _pair(client, isolated_env / "fixtures")
        _set_document_date(scenario["older_version_id"], None)
        _set_document_date(scenario["newer_version_id"], None)
        _force_same_document_type(scenario)
        _set_same_ingest_day(
            scenario["older_version_id"], scenario["newer_version_id"]
        )

        session = client.app.state.session_factory()
        try:
            same_day = compute_recency(
                session,
                scenario["older_version_id"],
                scenario["newer_version_id"],
            )
        finally:
            session.close()
        assert same_day == {
            "basis": "none",
            "newer_version_id": None,
            "older_version_id": None,
        }, same_day

        _sql(
            "UPDATE document_versions SET uploaded_at = ? WHERE id = ?",
            ("2026-06-02T09:00:00", scenario["newer_version_id"]),
        )
        session = client.app.state.session_factory()
        try:
            next_day = compute_recency(
                session,
                scenario["older_version_id"],
                scenario["newer_version_id"],
            )
        finally:
            session.close()
        assert next_day["basis"] == "upload_date", next_day
        assert next_day["newer_version_id"] == scenario["newer_version_id"]


def test_resolve_refuses_a_revision_event(isolated_env):
    """Acknowledgement is only for an unordered cross-document contradiction."""
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        investigated = client.post(
            f"/api/change-events/{scenario['change_event_id']}/investigate"
        )
        assert investigated.status_code == 200, investigated.text

        refused = client.post(
            f"/api/change-events/{scenario['change_event_id']}/resolve",
            json={"reason": "closing the revision", "actor": "operator"},
        )
        assert refused.status_code == 409, refused.text
        assert "cross-document" in refused.json()["detail"]
        detail = client.get(f"/api/change-events/{scenario['change_event_id']}").json()
        assert detail["status"] == "report_ready"
        assert detail["resolution"] is None


def test_automatic_opening_dedupes_per_field(isolated_env):
    """Two disagreements between two documents are two events, not one."""
    with make_client() as client:
        scenario = _pair(client, isolated_env / "fixtures")
        _set_document_date(scenario["older_version_id"], "2026-03-01")
        _set_document_date(scenario["newer_version_id"], "2026-05-24")
        _force_same_document_type(scenario)
        approve(client, scenario["older_claim_id"])

        older_carbon = wait_for_claim(
            client,
            scenario["product_id"],
            field_key="carbon_footprint_per_kg",
            version_id=scenario["older_version_id"],
            token="2.1",
        )
        approve(client, older_carbon["id"])
        newer_carbon = manual_claim(
            client, scenario["product_id"], "carbon_footprint_per_kg", "3.4"
        )
        _bind_claim_to_version(newer_carbon["id"], scenario["newer_version_id"])

        session = client.app.state.session_factory()
        try:
            opened = auto_open_cross_document_events(
                session,
                product_id=scenario["product_id"],
                version_id=scenario["newer_version_id"],
            )
            fields = sorted(event.field_key for event in opened)
        finally:
            session.close()
        assert fields == ["carbon_footprint_per_kg", "recycled_content"], fields

        session = client.app.state.session_factory()
        try:
            again = auto_open_cross_document_events(
                session,
                product_id=scenario["product_id"],
                version_id=scenario["newer_version_id"],
            )
        finally:
            session.close()
        assert again == [], "re-processing must not duplicate a per-field event"

        events = client.get(
            f"/api/change-events?product_id={scenario['product_id']}"
        ).json()["change_events"]
        assert sorted(event["field_key"] for event in events) == [
            "carbon_footprint_per_kg",
            "recycled_content",
        ], events


def test_at034_cross_document_no_ordering_is_a_contradiction(isolated_env):
    with make_client() as client:
        scenario = _pair(client, isolated_env / "fixtures")
        _set_document_date(scenario["older_version_id"], None)
        _set_document_date(scenario["newer_version_id"], None)
        _set_same_ingest_day(
            scenario["older_version_id"], scenario["newer_version_id"]
        )
        _force_same_document_type(scenario)
        approve(client, scenario["older_claim_id"])

        # The conflict row is not guaranteed to exist — delete it to prove the
        # event's end state cannot depend on one.
        _sql("DELETE FROM claim_conflicts WHERE product_id = ?", (scenario["product_id"],))
        assert _conflict_count(scenario["product_id"]) == 0

        created = _open_event(client, scenario)
        event_id = int(created["change_event_id"])
        assert created["kind"] == "cross_document"
        assert created["recency"]["basis"] == "none", created["recency"]
        assert created["recency"]["newer_version_id"] is None, (
            "no ordering means neither document is called newer"
        )

        investigated = client.post(f"/api/change-events/{event_id}/investigate")
        assert investigated.status_code == 200, investigated.text

        detail = client.get(f"/api/change-events/{event_id}").json()
        report = detail["impact_report"]
        assert report["source_pair"]["recency_basis"] == "none"
        assert report["unresolved_questions"], (
            "an unordered contradiction is never reported as settled"
        )
        actions = [action["action"] for action in report["recommended_actions"]]
        assert FLIP_ACTION not in actions, "no ordering means no replace recommendation"

        applied = client.post(f"/api/change-events/{event_id}/apply")
        assert applied.status_code == 200, applied.text
        assert applied.json()["flipped_claim_ids"] == []
        assert client.get(f"/api/change-events/{event_id}").json()["status"] == "report_ready"

        blank = client.post(f"/api/change-events/{event_id}/resolve", json={"reason": "   "})
        assert blank.status_code == 400, blank.text

        agent = client.post(
            f"/api/change-events/{event_id}/resolve",
            json={"reason": "reviewed", "actor": "agent-loop"},
        )
        assert agent.status_code == 403, agent.text

        closed = client.post(
            f"/api/change-events/{event_id}/resolve",
            json={
                "reason": "Both documents are undated and equally reliable; no value is preferred.",
                "actor": "operator",
            },
        )
        assert closed.status_code == 200, closed.text
        assert closed.json()["status"] == "resolved"

        resolved = client.get(f"/api/change-events/{event_id}").json()
        assert resolved["status"] == "resolved"
        assert resolved["resolved_at"]
        assert resolved["resolution"]["outcome"] == "contradiction_acknowledged"
        assert resolved["resolution"]["reason"]
        assert claim_row(scenario["older_claim_id"])["status"] == "verified", (
            "acknowledging a contradiction changes no claim"
        )
        assert claim_row(scenario["newer_claim_id"])["status"] != "verified"

        again = client.post(
            f"/api/change-events/{event_id}/resolve", json={"reason": "second attempt"}
        )
        assert again.status_code == 409, again.text
