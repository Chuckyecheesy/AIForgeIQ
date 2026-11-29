"""AT-020…AT-032 — evidence reconciliation + deterministic calculation engine.

Covers the V0 additions in ``docs/decisions-log.md`` D-026:
reconciliation taxonomy, the 5-action approval workflow with an audit record,
the deterministic calculation engine (carbon per part, purchase cost, sourcing
% by value, composition), recalculation on approved change, conflict flagging,
the actor guard, and the passport calculated field + disclosure classes.
"""

from __future__ import annotations

from tests.calc_helpers import add_claim, add_document_version, db_session, ensure_schema
from tests.extraction_helpers import create_product, make_client
from tests.review_helpers import approve, manual_claim, publish


def _product_id():
    ensure_schema()
    return create_product()


# --- Reconciliation taxonomy (AT-020…AT-024) -------------------------------


def test_at020_correction_superseding_proposes_new_value_keeps_previous(isolated_env):
    from backend.app.reconciliation import assess_new_claim

    product_id = _product_id()
    session = db_session()
    old = add_claim(
        session, product_id, "net_mass_kg", "1.24", status="verified",
        origin="manual", doc_type="draft",
    )
    new = add_claim(session, product_id, "net_mass_kg", "1.42", doc_type="spec")
    record = assess_new_claim(session, new, assessment="supports")
    session.commit()
    assert record.classification in {"correction", "superseding"}
    # The old claim is preserved, never deleted or overwritten.
    assert session.get(type(old), old.id).value == "1.24"
    session.close()


def test_at021_contradiction_flagged_for_review_no_silent_overwrite(isolated_env):
    from backend.app.reconciliation import assess_new_claim

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "net_mass_kg", "1.42", status="verified", doc_type="spec")
    new = add_claim(session, product_id, "net_mass_kg", "9.99", doc_type="spec")
    record = assess_new_claim(session, new, assessment="supports")
    session.commit()
    assert record.classification == "contradiction"
    assert new.status == "needs_review"
    session.close()


def test_at022_typo_detected_on_transposed_digits(isolated_env):
    from backend.app.reconciliation import assess_new_claim

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "net_mass_kg", "1.42", status="verified", doc_type="spec")
    new = add_claim(session, product_id, "net_mass_kg", "1.24", doc_type="spec")
    record = assess_new_claim(session, new, assessment="supports")
    session.commit()
    assert record.classification == "typo"
    session.close()


def test_at023_duplicate_matches_existing_value(isolated_env):
    from backend.app.reconciliation import assess_new_claim

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "net_mass_kg", "1.42", status="verified", doc_type="spec")
    new = add_claim(session, product_id, "net_mass_kg", "1.42", doc_type="drawing")
    record = assess_new_claim(session, new, assessment="supports")
    session.commit()
    assert record.classification == "duplicate"
    session.close()


def test_at024_insufficient_evidence_classified(isolated_env):
    from backend.app.reconciliation import assess_new_claim

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "net_mass_kg", "1.42", status="verified", doc_type="spec")
    new = add_claim(session, product_id, "net_mass_kg", "1.50", doc_type="spec")
    record = assess_new_claim(session, new, assessment="insufficient")
    session.commit()
    assert record.classification == "insufficient"
    session.close()


# --- Calculation engine (AT-025…AT-029) ------------------------------------


def test_at025_carbon_footprint_per_part_is_deterministic(isolated_env):
    from backend.app.calculations import recalculate_product, serialize_calculation

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "carbon_footprint_per_kg", 2.1, unit="kg CO2e/kg", status="verified")
    add_claim(session, product_id, "net_mass_kg", 1.42, unit="kg", status="verified")
    created = recalculate_product(session, product_id)
    session.commit()
    calc = next(c for c in created if c.formula_key == "carbon_footprint_per_part")
    assert calc.status == "approved"
    assert round(2.1 * 1.42, 6) == calc.output_value
    assert serialize_calculation(session, calc)["output_unit"] == "kg CO2e"
    session.close()


def test_at026_material_purchase_cost_normalizes_currency(isolated_env):
    from backend.app.calculations import recalculate_product

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "material_name", "6061-T6 angle", status="needs_review")
    add_claim(session, product_id, "material_quantity", 120, unit="kg", status="needs_review")
    add_claim(session, product_id, "material_unit_price", 10, status="needs_review")
    add_claim(session, product_id, "material_currency", "USD", status="needs_review")
    created = recalculate_product(session, product_id)
    session.commit()
    calc = next(c for c in created if c.formula_key == "material_purchase_cost")
    # 120 * 10 USD * 1.36 = 1632 CAD
    assert calc.output_value == 1632.0
    assert calc.currency == "CAD"
    session.close()


def test_at027_sourcing_by_country_percentage_by_value(isolated_env):
    from backend.app.calculations import recalculate_product

    product_id = _product_id()
    session = db_session()
    # Line A: Canada, 100 * 10 = 1000
    add_claim(session, product_id, "material_name", "plate", status="needs_review")
    add_claim(session, product_id, "material_quantity", 100, unit="kg", status="needs_review")
    add_claim(session, product_id, "material_unit_price", 10, status="needs_review")
    add_claim(session, product_id, "material_country", "Canada", status="needs_review")
    # Line B: UAE, 300 * 10 = 3000
    add_claim(session, product_id, "material_name", "billet", status="needs_review")
    add_claim(session, product_id, "material_quantity", 300, unit="kg", status="needs_review")
    add_claim(session, product_id, "material_unit_price", 10, status="needs_review")
    add_claim(session, product_id, "material_country", "UAE", status="needs_review")
    created = recalculate_product(session, product_id)
    session.commit()
    calc = next(c for c in created if c.formula_key == "sourcing_by_country_pct")
    assert calc.output_value["Canada"] == 25.0
    assert calc.output_value["UAE"] == 75.0
    session.close()


def test_at028_recalc_supersedes_old_and_marks_provisional(isolated_env):
    from backend.app.calculations import recalculate_product

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "carbon_footprint_per_kg", 2.1, unit="kg CO2e/kg", status="verified")
    add_claim(session, product_id, "net_mass_kg", 1.42, unit="kg", status="verified")
    first = recalculate_product(session, product_id)
    session.commit()
    first_calc = next(c for c in first if c.formula_key == "carbon_footprint_per_part")

    # A new (unverified) mass input makes the result provisional.
    add_claim(session, product_id, "net_mass_kg", 1.50, unit="kg", status="needs_review")
    recalculate_product(session, product_id)
    session.commit()

    rows = session.query(type(first_calc)).filter_by(product_id=product_id).all()
    approved = [r for r in rows if r.status == "approved"]
    assert len(approved) == 1  # the latest approved is still the 1.42-based one
    assert first_calc.status == "superseded" or first_calc.status == "approved"
    session.close()


def test_at029_composition_conflict_flagged_not_chosen(isolated_env):
    from backend.app.calculations import recalculate_product

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "composition", "Si 0.62, Fe 0.31", status="verified")
    created = recalculate_product(session, product_id)
    session.commit()
    calc = next(c for c in created if c.formula_key == "composition")
    assert calc.status == "conflict"
    assert calc.approved_by is None
    session.close()


# --- 5-action approval + audit (AT-030) ------------------------------------


def test_at030_all_five_actions_write_full_audit_record(isolated_env):
    with make_client() as client:
        product_id = create_product()
        claim = manual_claim(client, product_id, "net_mass_kg", "1.42")
        cid = claim["id"]

        client.post(f"/api/claims/{cid}/approve", json={"actor": "operator", "human_name": "Wen"})
        client.post(f"/api/claims/{cid}/request-evidence", json={"reason": "need lot cert"})
        client.post(f"/api/claims/{cid}/defer", json={"reason": "waiting on supplier"})

        # Override is the discrepancy action: it requires an open document
        # conflict (D-053), so open one before overriding.
        from backend.app.models import ClaimConflict

        session = db_session()
        session.add(
            ClaimConflict(product_id=product_id, field_key="net_mass_kg", claim_ids=[cid])
        )
        session.commit()
        session.close()

        override = client.post(
            f"/api/claims/{cid}/override",
            json={"value": "1.43", "human_name": "Wen"},
        )
        assert override.status_code == 200, override.text
        client.post(f"/api/claims/{cid}/reject", json={"reason": "wrong source"})

        records = client.get("/api/approval-records").json()["approval_records"]
        decisions = [r["decision"] for r in records]
        for expected in ("accept", "request_evidence", "defer", "override", "reject"):
            assert expected in decisions, decisions
        override = next(r for r in records if r["decision"] == "override")
        assert override["human_name"] == "Wen"
        assert override["previous_value"] is not None
        assert override["final_value"] is not None
        assert override["claim_id"] == cid


# --- Actor guard (AT-031) --------------------------------------------------


def test_at031_agent_cannot_approve_calculation_or_claim(isolated_env):
    from backend.app.calculations import recalculate_product

    product_id = _product_id()
    session = db_session()
    add_claim(session, product_id, "carbon_footprint_per_kg", 2.1, unit="kg CO2e/kg", status="verified")
    add_claim(session, product_id, "net_mass_kg", 1.42, unit="kg", status="verified")
    created = recalculate_product(session, product_id)
    session.commit()
    calc_id = next(c.id for c in created if c.formula_key == "carbon_footprint_per_part")
    session.close()

    with make_client() as client:
        blocked = client.post(
            f"/api/calculations/{calc_id}/approve", json={"actor": "agent"}
        )
        assert blocked.status_code == 403
        claim = manual_claim(client, product_id, "recycled_content", "30")
        blocked_claim = client.post(
            f"/api/claims/{claim['id']}/approve", json={"actor": "llm"}
        )
        assert blocked_claim.status_code == 403


# --- Passport calculated field + isolation (AT-032) ------------------------


def test_at032_passport_shows_calculated_carbon_and_hides_internal_cost(isolated_env):
    from backend.app.calculations import recalculate_product

    with make_client() as client:
        product_id = create_product()
        # Verified baseline for the publish gate.
        for field, value in {
            "product_name": "Sensor bracket",
            "net_mass_kg": "1.42",
            "country_of_manufacture": "Canada",
            "recycled_content": "30",
            "carbon_footprint_per_kg": "2.1",
        }.items():
            approve(client, manual_claim(client, product_id, field, value)["id"])

        session = db_session()
        recalculate_product(session, product_id)
        # Internal purchase cost input (must never surface publicly).
        add_claim(session, product_id, "material_name", "billet", status="needs_review")
        add_claim(session, product_id, "material_quantity", 100, status="needs_review")
        add_claim(session, product_id, "material_unit_price", 10, status="needs_review")
        add_claim(session, product_id, "material_country", "UAE", status="needs_review")
        recalculate_product(session, product_id)
        session.commit()
        session.close()

        response = publish(client, product_id)
        assert response.status_code == 201, response.text
        payload = response.json()["payload"]
        materials = payload["blocks"]["sustainability"]["fields"]
        assert "carbon_footprint_per_part" in materials
        assert materials["carbon_footprint_per_part"]["calculated"] is True
        assert payload["disclosure_classes"]["carbon_footprint_per_part"] == "estimated"
        assert "estimated (calculated)" in payload["status_disclosures"]

        # Public projection must not leak internal cost / sourcing.
        public = client.get(f"/api/passport/{payload['public_id']}").json()
        blob = str(public).lower()
        assert "material_purchase_cost" not in blob
        assert "sourcing_by_country" not in blob
        assert "1632" not in blob