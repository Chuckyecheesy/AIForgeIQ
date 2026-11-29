#!/usr/bin/env bash
# One-command demo rehearsal (specs/testing-and-acceptance.md P7).
#
# Runs the whole operator story against a throwaway SQLite database and upload
# directory through the real API, so the repo's project data is never touched:
#
#   * full story (default, LLM_PROFILE=mock): upload the seven corpus documents
#     plus the parked noise file, check the claims/conflicts/gaps, hit the
#     publish gate, approve one claim per block, resolve the mass conflict,
#     enter purchase line items, run the deterministic calculations, publish,
#     and verify the public projection + reconciliation/5-action audit.
#   * degraded story (LLM_PROFILE=off): a document is uploaded and
#     parsed but yields no claims; manual entry -> approve -> publish and the
#     calculation engine still work.
#
# Usage, from the repository root:
#
#   scripts/demo.sh                      # full story
#   LLM_PROFILE=off scripts/demo.sh      # degraded story
#
# Exit code 0 = the story completed; 1 = at least one check failed.

set -euo pipefail

cd "$(dirname "$0")/.."

WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/aiforgeiq-demo.XXXXXX")"
cleanup() { rm -rf "$WORKDIR"; }
trap cleanup EXIT

export DATABASE_PATH="$WORKDIR/db.sqlite"
export UPLOAD_DIR="$WORKDIR/uploads"
export PUBLIC_BASE_URL="${PUBLIC_BASE_URL:-http://localhost:3000}"
export LLM_PROFILE="${LLM_PROFILE:-mock}"

# The throwaway database is built by the migration chain, as a deploy is (D-059).
uv run --project backend alembic -c backend/alembic.ini upgrade head

echo "== AIForgeIQ demo rehearsal =="
echo "   LLM_PROFILE=$LLM_PROFILE  DB=$DATABASE_PATH"
echo

uv run --project backend python - <<'PY'
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path.cwd()
CORPUS = REPO_ROOT / "Avonbrook"
TERMINAL = {"complete", "failed", "unparseable", "parked"}

failures: list[str] = []


def check(ok: bool, message: str) -> bool:
    print(("PASS  " if ok else "FAIL  ") + message)
    if not ok:
        failures.append(message)
    return ok


def text(value) -> str:
    return "" if value is None else str(value).strip()


def upload(client, relative: str, product_id: int) -> dict:
    path = CORPUS / relative
    response = client.post(
        "/api/documents/upload",
        files={"file": (path.name, path.read_bytes())},
        data={"product_id": str(product_id)},
    )
    assert response.status_code == 201, (relative, response.status_code, response.text)
    return response.json()


def wait_for_ingestion(client, version_ids: list[int], timeout: float = 180.0) -> dict:
    deadline = time.monotonic() + timeout
    pending = set(version_ids)
    statuses: dict[int, str] = {}
    while pending and time.monotonic() < deadline:
        documents = client.get("/api/documents").json()["documents"]
        statuses = {
            version["id"]: version["ingest_status"]
            for document in documents
            for version in document["versions"]
        }
        pending = {vid for vid in pending if statuses.get(vid) not in TERMINAL}
        if pending:
            time.sleep(0.05)
    assert not pending, f"ingestion never finished: {pending}"
    return statuses


def claims(client, product_id: int) -> list[dict]:
    return client.get(f"/api/products/{product_id}/claims").json()["claims"]


def pick(claim_list, field_key: str, needle: str | None = None) -> dict | None:
    for claim in claim_list:
        if claim["field_key"] != field_key:
            continue
        if needle is not None and needle.lower() not in text(claim["value"]).lower():
            continue
        return claim
    return None


def approve(client, claim_id: int) -> None:
    response = client.post(
        f"/api/claims/{claim_id}/approve", json={"actor": "operator"}
    )
    assert response.status_code == 200, response.text


def calculations(client, product_id: int) -> list[dict]:
    return client.get(f"/api/calculations?product_id={product_id}").json()[
        "calculations"
    ]


def approved_calc(rows: list[dict], formula_key: str) -> dict | None:
    for row in rows:
        if row["formula_key"] == formula_key and row["status"] == "approved":
            return row
    return None


def open_conflict_id(product_id: int, field_key: str) -> int:
    """There is no conflicts listing endpoint (only resolve), so read the id."""
    import sqlite3

    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    try:
        row = connection.execute(
            "SELECT id FROM claim_conflicts "
            "WHERE product_id = ? AND field_key = ? AND resolved_at IS NULL "
            "ORDER BY id LIMIT 1",
            (product_id, field_key),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None, field_key
    return int(row[0])


def open_conflict_claim_ids(product_id: int, field_key: str) -> list[int]:
    """The claims the open conflict names, read from the stored row."""
    import json
    import sqlite3

    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    try:
        row = connection.execute(
            "SELECT claim_ids FROM claim_conflicts "
            "WHERE product_id = ? AND field_key = ? AND resolved_at IS NULL "
            "ORDER BY id LIMIT 1",
            (product_id, field_key),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None, field_key
    return [int(item) for item in json.loads(row[0])]


def manual(client, product_id: int, field_key: str, value) -> dict:
    response = client.post(
        "/api/claims",
        json={
            "product_id": product_id,
            "field_key": field_key,
            "value": value,
            "evidence_scope": "product_level",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def run_full_story(client, product_id: int) -> None:
    documents = [
        "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf",
        "04_Engineering/Drawings/AMB-230-D01_RevA.pdf",
        "04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx",
        "03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf",
        "03_Purchasing/Alumarel_FR/Certificat_usine_CU-25-0187.pdf",
        "05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx",
        "04_Engineering/Specs/AMB_Series_Product_Overview.pdf",
    ]
    noise = "99_Misc/Fantasy_Hockey_Pool_2025-26.xlsx"

    print("-- Act 1: upload and ingest --")
    versions = [upload(client, path, product_id)["version_id"] for path in documents]
    noise_version = upload(client, noise, product_id)["version_id"]
    client.post(f"/api/products/{product_id}/process")
    statuses = wait_for_ingestion(client, versions + [noise_version])

    check(
        all(statuses.get(vid) == "complete" for vid in versions),
        f"seven corpus documents reached complete ({statuses})",
    )
    check(
        statuses.get(noise_version) == "parked",
        "the noise spreadsheet parked with its reason",
    )

    listing = claims(client, product_id)
    summary = client.get(f"/api/products/{product_id}").json()
    check(len(listing) == 33, f"33 claims extracted (got {len(listing)})")
    check(
        summary["open_conflicts"] == 2,
        f"two open conflicts: net mass and cast origin (got {summary['open_conflicts']})",
    )
    check(
        set(summary["gaps"]) >= {"carbon_footprint_per_part", "substances_of_concern"},
        f"the [TBD] gaps stay gaps ({summary['gaps']})",
    )
    check(
        all(claim["status"] != "verified" for claim in listing),
        "nothing is auto-verified by ingestion",
    )

    print()
    print("-- Act 2/3: the gate, then human approvals --")
    refused = client.post(
        f"/api/products/{product_id}/passport/publish", json={"actor": "operator"}
    )
    check(refused.status_code == 400, "publish is refused with no verified claim")

    approvals = {}
    for field in ("product_name", "country_of_manufacture", "recycled_content"):
        claim = pick(listing, field)
        assert claim is not None, field
        approvals[field] = claim["id"]
    materials = pick(listing, "main_materials", "6061-T6") or pick(
        listing, "main_materials"
    )
    assert materials is not None, "main_materials"
    approvals["main_materials"] = materials["id"]
    carbon = pick(listing, "carbon_footprint_per_kg", "2.1")
    assert carbon is not None, "carbon_footprint_per_kg"
    approvals["carbon_footprint_per_kg"] = carbon["id"]

    for field, claim_id in approvals.items():
        approve(client, claim_id)
        print(f"      approved {field} (#{claim_id})")

    mass_conflict_id = open_conflict_id(product_id, "net_mass_kg")
    heavy = next(
        claim
        for claim in listing
        if claim["field_key"] == "net_mass_kg" and text(claim["value"]) == "1.42"
    )
    light = next(
        claim
        for claim in listing
        if claim["field_key"] == "net_mass_kg" and text(claim["value"]) == "1.24"
    )
    resolved = client.post(
        f"/api/claim-conflicts/{mass_conflict_id}/resolve",
        json={
            "approved_claim_id": heavy["id"],
            "rejected_claim_ids": [light["id"]],
            "operator_reason": "spec sheet p.1 states 1.42 kg; the draft is superseded",
            "actor": "operator",
        },
    )
    check(resolved.status_code == 200, "the mass conflict resolves to 1.42 kg (human call)")

    print()
    print("-- Act 3b: reconciliation + calculations --")
    assessments = client.get(
        f"/api/reconciliation-assessments?product_id={product_id}"
    ).json()["reconciliation_assessments"]
    check(len(assessments) > 0, f"reconciliation assessments persisted ({len(assessments)})")
    check(
        any(item["classification"] == "contradiction" or item["classification"] == "typo"
            or item["classification"] == "correction" for item in assessments),
        "the mass disagreement is classified deterministically",
    )

    purchase = [
        ("material_name", "6061-T6 angle"),
        ("material_quantity", 120),
        ("material_unit_price", 10),
        ("material_currency", "USD"),
        ("material_country", "Canada"),
    ]
    for field, value in purchase:
        manual(client, product_id, field, value)
    client.post(f"/api/products/{product_id}/recalculate")

    rows = calculations(client, product_id)
    carbon_calc = approved_calc(rows, "carbon_footprint_per_part")
    check(carbon_calc is not None, "carbon_footprint_per_part is calculated and approved")
    if carbon_calc:
        check(
            abs(float(carbon_calc["output_value"]) - round(2.1 * 1.42, 6)) < 1e-9,
            f"carbon per part = 2.1 x 1.42 = {carbon_calc['output_value']} kg CO2e",
        )
        check(
            carbon_calc["approved_by"] == "system:deterministic",
            "deterministic code owns the calculation approval",
        )
    cost_calc = approved_calc(rows, "material_purchase_cost")
    check(
        cost_calc is not None and float(cost_calc["output_value"]) == 1632.0,
        "purchase cost = 120 x 10 USD x 1.36 = 1632 CAD",
    )
    sourcing = approved_calc(rows, "sourcing_by_country_pct")
    check(
        sourcing is not None and sourcing["output_value"] == {"Canada": 100.0},
        f"sourcing share by purchase value ({sourcing and sourcing['output_value']})",
    )

    print()
    print("-- Act 4: publish and the public projection --")
    published = client.post(
        f"/api/products/{product_id}/passport/publish", json={"actor": "operator"}
    )
    check(published.status_code == 201, "publish v1 succeeds once every block has a claim")
    payload = published.json()["payload"]
    sustainability = payload["blocks"]["sustainability"]["fields"]
    check(
        "carbon_footprint_per_part" in sustainability,
        "the passport carries the calculated carbon per part",
    )
    check(
        payload["disclosure_classes"].get("carbon_footprint_per_part") == "estimated",
        "the calculated value is disclosed as estimated",
    )
    check(
        "estimated (calculated)" in payload["status_disclosures"],
        "the estimated (calculated) status disclosure is published",
    )

    public = client.get(f"/api/passport/{payload['public_id']}")
    blob = str(public.json()).lower()
    check(public.status_code == 200, "the public passport URL serves the snapshot")
    check(
        "material_purchase_cost" not in blob and "sourcing_by_country" not in blob,
        "internal cost and sourcing never reach the public projection",
    )

    print()
    print("-- Act 5: five-action audit --")
    # The five actions are the response to a flagged discrepancy, so they run on
    # a claim the still-open cast-origin conflict names: Override verifies in one
    # act only where documents disagree (D-053). A quiet claim can only be edited.
    cast_conflict_ids = set(open_conflict_claim_ids(product_id, "country_of_metal_cast"))
    audited = next(
        (claim for claim in listing if claim["id"] in cast_conflict_ids),
        None,
    )
    assert audited is not None, "a claim from the cast-origin conflict"
    actions = [
        ("approve", {"actor": "operator", "human_name": "operator"}),
        ("request-evidence", {"reason": "need the mill certificate for the cast country"}),
        ("defer", {"reason": "waiting on the supplier"}),
        ("override", {"value": "Canada", "human_name": "operator"}),
        ("reject", {"reason": "superseded by the mill certificate"}),
    ]
    for action, body in actions:
        response = client.post(f"/api/claims/{audited['id']}/{action}", json=body)
        check(response.status_code == 200, f"{action} accepted (#{audited['id']})")

    remaining = {claim["id"] for claim in claims(client, product_id)}
    check(
        audited["id"] not in remaining,
        f"the rejected claim left the working set (#{audited['id']})",
    )

    records = client.get("/api/approval-records").json()["approval_records"]
    decisions = {record["decision"] for record in records}
    check(
        {"accept", "override", "reject", "request_evidence", "defer"} <= decisions,
        f"all five decisions are audited ({sorted(decisions)})",
    )
    blocked = client.post(
        f"/api/claims/{audited['id']}/approve", json={"actor": "agent"}
    )
    check(blocked.status_code == 403, "an agent actor cannot approve (403)")


def run_degraded_story(client, product_id: int) -> None:
    print("-- Degraded mode: no providers, manual entry owns the path --")
    version = upload(
        client, "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf", product_id
    )["version_id"]
    client.post(f"/api/products/{product_id}/process")
    statuses = wait_for_ingestion(client, [version])
    check(statuses.get(version) in TERMINAL, f"the document parsed and indexed ({statuses})")
    check(
        len(claims(client, product_id)) == 0,
        "no claims are auto-extracted with LLM_PROFILE=off",
    )

    for field, value in {
        "product_name": "TIG-welded aluminium sensor bracket",
        "main_materials": "6061-T6 aluminium",
        "country_of_manufacture": "Canada",
        "recycled_content": "30",
        "carbon_footprint_per_kg": "2.1",
        "net_mass_kg": "1.42",
    }.items():
        claim = manual(client, product_id, field, value)
        approve(client, claim["id"])
        print(f"      entered and approved {field} (manual claim #{claim['id']})")

    client.post(f"/api/products/{product_id}/recalculate")
    carbon = approved_calc(
        calculations(client, product_id), "carbon_footprint_per_part"
    )
    check(carbon is not None, "the calculation engine runs without any provider")
    if carbon:
        check(
            abs(float(carbon["output_value"]) - round(2.1 * 1.42, 6)) < 1e-9,
            f"carbon per part = {carbon['output_value']} kg CO2e",
        )

    published = client.post(
        f"/api/products/{product_id}/passport/publish", json={"actor": "operator"}
    )
    check(published.status_code == 201, "publish succeeds with every provider off")
    if published.status_code == 201:
        payload = published.json()["payload"]
        public = client.get(f"/api/passport/{payload['public_id']}")
        check(public.status_code == 200, "the public passport serves in degraded mode")
        check(
            "material_purchase_cost" not in str(public.json()).lower(),
            "internal calculation inputs stay private",
        )


def main() -> int:
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from backend.seed import run_seed

    settings = Settings()
    run_seed(settings)

    with TestClient(create_app(settings)) as client:
        product_id = client.get("/api/products/1").json()["id"]
        degraded = settings.llm_profile == "off"
        if degraded:
            run_degraded_story(client, product_id)
        else:
            run_full_story(client, product_id)

    print()
    if failures:
        print(f"DEMO: FAIL ({len(failures)} check(s))")
        for message in failures:
            print(f"  - {message}")
        return 1
    print("DEMO: PASS")
    return 0


sys.exit(main())
PY
