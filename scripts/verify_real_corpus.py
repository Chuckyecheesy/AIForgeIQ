#!/usr/bin/env python
"""Repeatable real-corpus gate for Phase 3 (specs/testing-and-acceptance.md P3).

Uploads the six real Avonbrook AMB-230 documents through the real API
(upload -> ``POST /process`` -> poll -> claims/evidence) on a throwaway
database and asserts the phase gate:

1. all six versions reach ``complete``;
2. every non-gap claim traces to its verbatim evidence passage (raw value,
   numeric match, or value tokens — covers French comma decimals and the draft
   ``0.3`` -> 30 % normalization);
3. exactly one conflict: net mass 1.24 vs 1.42 kg; every competing mass claim is
   ``needs_review`` and ingestion never auto-verifies anything;
4. the draft ``[TBD]`` rows surface as gap signals (null value, needs_review);
5. French provenance stays verbatim (accented fiche text) with
   ``supplier_typical`` scope and a normalized 30 % value;
6. prose claims are product-scoped: the multi-variant overview only contributes
   AMB-230 material claims (D-015).

Usage (from the repo root, no network, no provider):

    uv run --project backend python scripts/verify_real_corpus.py

or from ``backend/``:

    uv run python ../scripts/verify_real_corpus.py

Exit code 0 = gate passes; 1 = at least one check failed. Project data is never
touched (temporary SQLite DB + upload directory) and ``LLM_PROFILE=mock`` with
the ``JEV_*`` family unset keeps the run deterministic and offline.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DOCUMENTS = (
    "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf",
    "04_Engineering/Drawings/AMB-230-D01_RevA.pdf",
    "04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx",
    "05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx",
    "03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf",
    "04_Engineering/Specs/AMB_Series_Product_Overview.pdf",
)

TERMINAL = {"complete", "failed", "unparseable", "parked"}
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
OTHER_VARIANTS = ("AMB-210", "AMB-220", "AMB-240", "AMB-250")

MANUFACTURER = (
    "Avonbrook Precision Works (Example) Inc.",
    "77 Millrace Industrial Road, Stratford, ON N5A 9Z9, Canada",
)


def _numbers(text: str) -> set[float]:
    return {round(float(match.replace(",", ".")), 4) for match in NUMBER.findall(text or "")}


class Gate:
    def __init__(self) -> None:
        self.failures: list[str] = []

    def check(self, ok: bool, message: str) -> bool:
        print(("PASS  " if ok else "FAIL  ") + message)
        if not ok:
            self.failures.append(message)
        return ok


def _connect() -> sqlite3.Connection:
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def _seed_product() -> int:
    connection = _connect()
    try:
        connection.execute(
            "INSERT INTO manufacturers (name, legal_address) VALUES (?, ?)", MANUFACTURER
        )
        manufacturer_id = connection.execute(
            "SELECT id FROM manufacturers"
        ).fetchone()["id"]
        connection.execute(
            "INSERT INTO products (manufacturer_id, part_number, customer_part_number, name, public_id) "
            "VALUES (?, 'AMB-230', 'LH-SB-0230', 'TIG-welded aluminium sensor bracket', 'corpus-gate')",
            (manufacturer_id,),
        )
        product_id = connection.execute(
            "SELECT id FROM products WHERE part_number = 'AMB-230'"
        ).fetchone()["id"]
        connection.commit()
        return int(product_id)
    finally:
        connection.close()


def _conflicts() -> list[dict]:
    connection = _connect()
    try:
        rows = connection.execute(
            "SELECT field_key, claim_ids, resolved_at FROM claim_conflicts"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def _traces(claim: dict, verbatim: str, units: list[dict]) -> bool:
    if claim.get("value") is None:
        return True
    if not units:
        return False
    meta = claim.get("extraction_meta") or {}
    value = str(claim["value"])
    raw = str(meta.get("raw_value") or "")
    lowered = verbatim.lower()
    if value.lower() in lowered or (raw and raw.lower()[:48] in lowered):
        return True
    if _numbers(value) & _numbers(verbatim):
        return True
    tokens = re.findall(r"[a-zA-Z\u00c0-\u017f]{4,}", value.lower())[:2]
    return bool(tokens) and all(token in lowered for token in tokens)


def main() -> int:
    gate = Gate()
    corpus = REPO_ROOT / "Avonbrook"
    missing = [name for name in DOCUMENTS if not (corpus / name).is_file()]
    if missing:
        print("missing corpus documents: " + ", ".join(missing))
        return 1

    temp_dir = Path(tempfile.mkdtemp(prefix="aiforgeiq-corpus-gate-"))
    os.environ["DATABASE_PATH"] = str(temp_dir / "db.sqlite")
    os.environ["UPLOAD_DIR"] = str(temp_dir / "uploads")
    os.environ["LLM_PROFILE"] = "mock"
    for key in ("JEV_PROFILE", "JEV_API_URL", "JEV_API_KEY"):
        os.environ.pop(key, None)

    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app

    try:
        with TestClient(create_app(Settings(_env_file=None))) as client:
            product_id = _seed_product()

            uploaded: dict[str, dict] = {}
            for name in DOCUMENTS:
                path = corpus / name
                response = client.post(
                    "/api/documents/upload",
                    files={"file": (path.name, path.read_bytes())},
                    data={"product_id": str(product_id)},
                )
                if response.status_code != 201:
                    print(f"upload failed for {name}: {response.status_code} {response.text}")
                    return 1
                uploaded[name] = response.json()

            queued = client.post(f"/api/products/{product_id}/process").json()["queued_versions"]
            deadline = time.monotonic() + 180
            pending = set(queued)
            documents: list[dict] = []
            while pending and time.monotonic() < deadline:
                documents = client.get("/api/documents").json()["documents"]
                statuses = {
                    version["id"]: version["ingest_status"]
                    for document in documents
                    for version in document["versions"]
                }
                pending = {item for item in pending if statuses.get(item) not in TERMINAL}
                if pending:
                    time.sleep(0.1)

            documents = client.get("/api/documents").json()["documents"]
            version_status = {
                version["id"]: version["ingest_status"]
                for document in documents
                for version in document["versions"]
            }
            title_by_version = {
                version["id"]: document["title"]
                for document in documents
                for version in document["versions"]
            }
            print("== ingestion ==")
            for name, info in uploaded.items():
                print(f"{Path(name).name:52s} {version_status.get(info['version_id'])}")
            gate.check(
                all(status == "complete" for status in version_status.values()),
                f"all versions complete (got {sorted(set(version_status.values()))})",
            )

            claims = client.get(f"/api/products/{product_id}/claims").json()["claims"]
            print(f"\n== claims ({len(claims)}) ==")
            trace_violations: list[str] = []
            for claim in sorted(claims, key=lambda item: (item["field_key"], str(item["value"]))):
                units = client.get(f"/api/claims/{claim['id']}/evidence").json()["evidence"]
                verbatim = " ".join(unit["verbatim_text"] or "" for unit in units)
                locator = units[0]["locator"] if units else None
                title = title_by_version.get(claim["source_document_version_id"], "?")
                print(
                    f"{claim['field_key']:27s} {str(claim['value'])[:38]:38s} "
                    f"{claim['evidence_scope']:16s} {claim['status']:13s} "
                    f"{title[:32]:32s} {locator}"
                )
                if not _traces(claim, verbatim, units):
                    trace_violations.append(f"{claim['field_key']}={claim['value']!r}")
            gate.check(
                not trace_violations,
                f"every claim traces to its verbatim evidence ({len(trace_violations)} violations)",
            )
            for violation in trace_violations:
                print("      untraceable:", violation)

            conflicts = _conflicts()
            print("\n== conflicts ==")
            for conflict in conflicts:
                claim_ids = conflict["claim_ids"]
                if isinstance(claim_ids, str):
                    claim_ids = json.loads(claim_ids)
                values = [str(item["value"]) for item in claims if item["id"] in set(claim_ids)]
                print(f"{conflict['field_key']}: ids={claim_ids} values={values}")

            mass = [item for item in claims if item["field_key"] == "net_mass_kg"]
            mass_values = {str(item["value"]) for item in mass}
            gate.check(
                {"1.24", "1.42"} <= mass_values,
                f"1.24 and 1.42 both claimed (got {sorted(mass_values)})",
            )
            gate.check(
                len([item for item in conflicts if item["field_key"] == "net_mass_kg"]) == 1,
                "exactly one unresolved net_mass_kg conflict",
            )
            gate.check(
                {item["field_key"] for item in conflicts} == {"net_mass_kg"},
                f"no false conflicts on other fields (got {sorted(item['field_key'] for item in conflicts)})",
            )
            gate.check(
                all(item["status"] == "needs_review" for item in mass),
                "every competing mass claim is needs_review",
            )
            gate.check(
                all(item["status"] != "verified" for item in claims),
                "ingestion never verifies a claim",
            )

            gaps = [item for item in claims if item["value"] is None]
            print("\n== gaps ==")
            for gap in gaps:
                reason = (gap.get("extraction_meta") or {}).get("gap_reason")
                print(f"{gap['field_key']:27s} {gap['status']:13s} {reason}")
            gate.check(
                {"carbon_footprint_per_part", "substances_of_concern"}
                <= {gap["field_key"] for gap in gaps},
                "[TBD] gaps surface as gap signals",
            )

            print("\n== French provenance ==")
            french = [
                item
                for item in claims
                if str(title_by_version.get(item["source_document_version_id"], "")).startswith(
                    "Fiche_technique"
                )
            ]
            recycled = [item for item in french if item["field_key"] == "recycled_content"]
            gate.check(bool(recycled), "French fiche yields a recycled_content claim")
            if recycled:
                units = client.get(
                    f"/api/claims/{recycled[0]['id']}/evidence"
                ).json()["evidence"]
                verbatim = units[0]["verbatim_text"]
                gate.check("recycl\u00e9" in verbatim, "accented French text kept verbatim in evidence")
                gate.check(
                    recycled[0]["evidence_scope"] == "supplier_typical",
                    "typical value tagged supplier_typical",
                )
                gate.check(
                    str(recycled[0]["value"]) in {"30", "30.0"},
                    f"value normalized to 30 (got {recycled[0]['value']})",
                )

            print("\n== product scoping (D-015) ==")
            overview = [
                item
                for item in claims
                if str(title_by_version.get(item["source_document_version_id"], "")).startswith(
                    "AMB_Series_Product_Overview"
                )
            ]
            overview_materials = [
                item for item in overview if item["field_key"] == "main_materials"
            ]
            for item in overview:
                print(f"{item['field_key']:27s} {str(item['value'])[:60]}")
            gate.check(
                len(overview_materials) == 1,
                f"overview contributes exactly one AMB-230 material claim (got {len(overview_materials)})",
            )
            if overview_materials:
                value = str(overview_materials[0]["value"])
                gate.check(
                    "6061-T6" in value and "stainless" not in value.lower(),
                    "overview material claim is the AMB-230 6061-T6 description",
                )
                # The PDF wraps this sentence after "for": the claim keeps both
                # lines, so a published material never ends mid-phrase
                # (D-040).
                gate.check(
                    "lightweight stiffness" in value and value.rstrip().endswith("corrosion resistance."),
                    f"overview material claim is the whole wrapped sentence (got {value!r})",
                )

            print("\n== draft DPP applicability (D-040) ==")
            draft = [
                item
                for item in claims
                if str(title_by_version.get(item["source_document_version_id"], "")).startswith(
                    "DPP_Data_Draft"
                )
            ]
            for item in draft:
                if item["field_key"] in {
                    "recycled_content",
                    "carbon_footprint_per_kg",
                    "main_materials",
                }:
                    print(
                        f"{item['field_key']:27s} {str(item['value'])[:40]:40s} "
                        f"{item['evidence_scope']}"
                    )
            for field_key in ("recycled_content", "carbon_footprint_per_kg"):
                scopes = {
                    item["evidence_scope"] for item in draft if item["field_key"] == field_key
                }
                gate.check(
                    scopes == {"supplier_typical"},
                    f"draft DPP {field_key} is the supplier's typical figure "
                    f"(got {sorted(scopes)})",
                )
            draft_materials = [item for item in draft if item["field_key"] == "main_materials"]
            gate.check(
                all(item["evidence_scope"] == "product_level" for item in draft_materials),
                "draft DPP main material stays product_level",
            )
            gate.check(
                not any(
                    marker in str(item["value"])
                    for item in overview
                    for marker in OTHER_VARIANTS
                ),
                "no overview claim references another AMB variant",
            )
            gate.check(
                not any("Five distinct configurations" in str(item["value"]) for item in overview),
                "series-level marketing sentences yield no AMB-230 claim",
            )
            gate.check(len(claims) >= 25, f"claim count still substantial ({len(claims)})")

        print("\n== GATE:", "PASS" if not gate.failures else f"FAIL ({len(gate.failures)})", "==")
        return 0 if not gate.failures else 1
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
