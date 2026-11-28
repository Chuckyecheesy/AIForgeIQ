"""Phase 4 red baseline — publish gate, immutable snapshots, public isolation.

Acceptance: AT-013 (publishing is a human action gated on every block having a
verified claim; republication keeps ``public_id`` and serves the latest
snapshot), AT-015 (the public projection exposes no evidence text, internal
markers or agent reports), and the degraded-mode end-to-end path
(``LLM_PROFILE=off`` with the ``JEV_*`` family unset).
"""

from __future__ import annotations

import json

from tests.extraction_helpers import create_product, make_client
from tests.review_helpers import (
    approve,
    edit,
    manual_claim,
    passport_rows,
    publish,
    reject,
)

BLOCK_FIELDS = {
    "product_name": "TIG-welded aluminium sensor bracket",
    "net_mass_kg": "1.42",
    "country_of_manufacture": "Canada",
    "recycled_content": "30",
}

PUBLIC_KEYS = {
    "public_id",
    "version",
    "published_at",
    "manufacturer",
    "product",
    "blocks",
    "completeness_pct",
    "status_disclosures",
    "disclosure_classes",
    "gap_disclosures",
    # Source & Gap X-Ray: document names/types/refs per field, never passages.
    "sources",
}


def _verify_baseline(client, product_id: int, fields=BLOCK_FIELDS) -> dict[str, int]:
    ids: dict[str, int] = {}
    for field_key, value in fields.items():
        claim = manual_claim(client, product_id, field_key, value)
        approve(client, claim["id"])
        ids[field_key] = claim["id"]
    return ids


def test_publish_gate_blocks_until_every_block_has_a_verified_claim(isolated_env):
    with make_client() as client:
        product_id = create_product()
        identity = manual_claim(client, product_id, "product_name", "Sensor bracket")
        approve(client, identity["id"])

        blocked = publish(client, product_id)
        assert blocked.status_code == 400, blocked.text
        detail = str(blocked.json().get("detail", "")).lower()
        assert "block" in detail and ("origin" in detail or "material" in detail)
        assert passport_rows(product_id) == []


def test_at013_publish_creates_v1_snapshot_with_only_verified_fields(isolated_env):
    with make_client() as client:
        product_id = create_product()
        _verify_baseline(client, product_id)

        response = publish(client, product_id)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["version_no"] == 1
        assert body["public_id"]

        payload = body["payload"]
        assert set(payload["blocks"]) == {"identity", "materials", "origin", "sustainability"}
        assert payload["completeness_pct"] == 16.0  # 4 verified fields / 25
        assert (
            payload["blocks"]["materials"]["fields"]["net_mass_kg"]["value"]
            in {"1.42", 1.42}
        )
        assert set(payload) <= PUBLIC_KEYS | {"qr_target"}

        stored = passport_rows(product_id)
        assert len(stored) == 1
        assert stored[0]["public_id"] == body["public_id"]
        assert json.loads(stored[0]["payload"])["completeness_pct"] == 16.0


def test_republish_keeps_public_id_and_serves_the_latest_snapshot(isolated_env):
    with make_client() as client:
        product_id = create_product()
        ids = _verify_baseline(client, product_id)
        first = publish(client, product_id)
        assert first.status_code == 201, first.text
        public_id = first.json()["public_id"]

        edit(client, ids["net_mass_kg"], "1.41")
        approve(client, ids["net_mass_kg"])
        second = publish(client, product_id)
        assert second.status_code == 201, second.text
        assert second.json()["public_id"] == public_id
        assert second.json()["version_no"] == 2

        public = client.get(f"/api/passport/{public_id}")
        assert public.status_code == 200, public.text
        payload = public.json()
        assert payload["version"] == 2
        assert payload["blocks"]["materials"]["fields"]["net_mass_kg"]["value"] in {
            "1.41",
            1.41,
        }


def test_at015_public_projection_exposes_no_internal_content(isolated_env):
    with make_client() as client:
        product_id = create_product()
        approved = manual_claim(client, product_id, "net_mass_kg", "1.42")
        approve(client, approved["id"])
        competing = manual_claim(client, product_id, "net_mass_kg", "1.24")
        reject(client, competing["id"], "unsourced draft value")
        for field_key, value in (
            ("product_name", "Sensor bracket"),
            ("country_of_manufacture", "Canada"),
            ("recycled_content", "30"),
        ):
            approve(client, manual_claim(client, product_id, field_key, value)["id"])

        published = publish(client, product_id)
        assert published.status_code == 201, published.text
        public_id = published.json()["public_id"]

        response = client.get(f"/api/passport/{public_id}")
        assert response.status_code == 200
        payload = response.json()
        serialized = json.dumps(payload)

        assert PUBLIC_KEYS <= set(payload)
        assert "1.24" not in serialized
        assert "Net mass" not in serialized
        assert "DO NOT SHARE" not in serialized
        assert "INTERNAL" not in serialized
        assert "evidence" not in payload
        assert "agent_run" not in payload


def test_degraded_mode_manual_entry_to_publish_end_to_end(isolated_env, monkeypatch):
    monkeypatch.setenv("LLM_PROFILE", "off")
    for key in ("JEV_PROFILE", "JEV_API_URL", "JEV_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    with make_client() as client:
        product_id = create_product()
        _verify_baseline(client, product_id)
        response = publish(client, product_id)
        assert response.status_code == 201, response.text

        public = client.get(f"/api/passport/{response.json()['public_id']}")
        assert public.status_code == 200
        assert public.json()["version"] == 1


def test_under_review_fields_are_filed_under_their_block(isolated_env):
    """The under-review list is grouped by the four passport cards."""
    with make_client() as client:
        product_id = create_product()
        _verify_baseline(client, product_id)
        # Known to the corpus, not published: one field in two other blocks.
        manual_claim(client, product_id, "product_identifier", "LH-SB-0230")
        manual_claim(client, product_id, "carbon_footprint_per_kg", "2.1")

        response = publish(client, product_id)
        assert response.status_code == 201, response.text
        payload = response.json()["payload"]

        filed = {
            field for block in payload["blocks"].values() for field in block["under_review"]
        }
        assert filed == {entry.split(":")[0] for entry in payload["gap_disclosures"]}
        assert payload["blocks"]["identity"]["under_review"] == ["product_identifier"]
        assert payload["blocks"]["sustainability"]["under_review"] == [
            "carbon_footprint_per_kg"
        ]
        assert payload["blocks"]["materials"]["under_review"] == []
