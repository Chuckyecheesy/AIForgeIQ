"""P6 follow-ups — operator ``provider_status`` and the public X-Ray sources.

Both were recorded as deliberate gaps in D-033; this suite pins them:

* ``GET /api/dashboard`` reports the provider profiles that are **actually**
  active (a requested-but-unverified Jev profile is a RuleGrader fallback with a
  warning, never a profile that reads as enabled but is not), plus processing
  activity and the blocks that would block a publish;
* the published projection carries per-field source summaries — document name,
  type and locator refs — and never the evidence passage it came from (AT-015).
"""

from __future__ import annotations

import json

from tests.extraction_helpers import (
    create_product,
    make_client,
    process,
    upload,
    wait_for_claims,
)
from tests.review_helpers import approve, manual_claim, publish


def test_dashboard_reports_the_active_provider_profiles(isolated_env):
    with make_client() as client:
        product_id = create_product()
        response = client.get("/api/dashboard")
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["provider_status"]["llm"] == "mock"
        assert body["provider_status"]["jev"] == "rule"
        assert body["provider_status"]["warnings"] == []

        assert any(item["id"] == product_id for item in body["products"])
        assert set(body["processing"]) == {
            "documents",
            "versions",
            "pending_versions",
            "by_status",
        }
        assert body["processing"]["documents"] == 0
        assert body["open_conflicts"] == 0
        assert set(body["unpublishable_blocks"]) == {
            "identity",
            "materials",
            "origin",
            "sustainability",
        }


def test_dashboard_warns_that_a_requested_jev_profile_is_a_rule_fallback(isolated_env, monkeypatch):
    monkeypatch.setenv("JEV_PROFILE", "jev")
    with make_client() as client:
        body = client.get("/api/dashboard").json()

        assert body["provider_status"]["jev"] == "rule"
        warnings = body["provider_status"]["warnings"]
        assert warnings, "a requested-but-unwired Jev profile must be reported"
        assert "unverified" in warnings[0].lower()


def test_passport_xray_names_the_source_document_without_its_evidence_text(isolated_env, tmp_path):
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    with make_client() as client:
        product_id = create_product()
        upload(client, tmp_path / "fixtures" / "product_spec_sheet.pdf", product_id)
        process(client, product_id)

        claims = wait_for_claims(client, product_id)
        sourced = next(
            claim
            for claim in claims
            if claim["field_key"] == "net_mass_kg" and claim["evidence_ids"]
        )
        approve(client, sourced["id"])
        # The other three blocks still need a verified claim for the gate.
        for field_key, value in (
            ("product_name", "Sensor bracket"),
            ("country_of_manufacture", "Canada"),
            ("recycled_content", "30"),
        ):
            approve(client, manual_claim(client, product_id, field_key, value)["id"])

        published = publish(client, product_id)
        assert published.status_code == 201, published.text
        response = client.get(f"/api/passport/{published.json()['public_id']}")
        assert response.status_code == 200, response.text
        payload = response.json()

        entry = payload["sources"]["net_mass_kg"][0]
        assert entry["title"], entry
        assert entry["doc_type"], entry
        # Locator refs, e.g. "p.1" — the page the value was read from.
        assert any(ref.startswith("p.") for ref in entry["refs"]), entry

        serialized = json.dumps(payload)
        assert "Net mass" not in serialized, "evidence text leaked into the public payload"
        assert "Not real product data" not in serialized
        assert "DO NOT SHARE" not in serialized
        assert "INTERNAL" not in serialized
