#!/usr/bin/env python
"""Compare OpenRouter extraction against the deterministic corpus gate.

Runs the six real Avonbrook AMB-230 documents through the real API
(upload -> ``POST /process`` -> poll -> claims/evidence) twice, on throwaway
databases: once with ``LLM_PROFILE=mock`` (the deterministic baseline the Phase 3
gate asserts) and once with ``LLM_PROFILE=openrouter``. It then reports claim
counts, the net-mass conflict, lot-level recycled content, gaps, values that do
not trace back to their evidence, and the per-document cost of the model run.

Read-only with respect to project data: each run uses its own temporary SQLite
file and upload directory. The only external traffic is the OpenRouter calls of
the second run.

Usage (from the repo root)::

    uv run --project backend python scripts/compare_openrouter_corpus.py

Exit code 0 = both runs completed and the report was printed; 1 = the corpus is
missing or a run failed.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for _path in (REPO_ROOT, REPO_ROOT / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from verify_real_corpus import DOCUMENTS, MANUFACTURER, TERMINAL, _traces

OTHER_VARIANTS = ("AMB-210", "AMB-220", "AMB-240", "AMB-250")


class UsageRecorder:
    """Provider wrapper that records usage per ``extract_claims`` call.

    ``app.state.llm_provider`` is read once per ``POST /process``, so wrapping it
    before the request attributes every call (and its cost) to a document.
    """

    def __init__(self, inner) -> None:
        self.inner = inner
        self.calls: list[dict] = []

    def extract_claims(self, units, *, part_number=None, doc_type=None):
        result = self.inner.extract_claims(
            units, part_number=part_number, doc_type=doc_type
        )
        self.calls.append(
            {
                "unit_ids": [unit["id"] for unit in units],
                "doc_type": doc_type,
                "usage": dict(getattr(self.inner, "last_usage", None) or {}),
                "degraded": bool(getattr(self.inner, "degraded", False)),
                "error": getattr(self.inner, "last_error", None),
                "claims": len(result),
            }
        )
        return result


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection


def _seed_product(db_path: Path) -> int:
    connection = _connect(db_path)
    try:
        connection.execute(
            "INSERT INTO manufacturers (name, legal_address) VALUES (?, ?)", MANUFACTURER
        )
        manufacturer_id = connection.execute(
            "SELECT id FROM manufacturers"
        ).fetchone()["id"]
        connection.execute(
            "INSERT INTO products (manufacturer_id, part_number, customer_part_number, name, public_id) "
            "VALUES (?, 'AMB-230', 'LH-SB-0230', 'TIG-welded aluminium sensor bracket', 'compare')",
            (manufacturer_id,),
        )
        product_id = connection.execute(
            "SELECT id FROM products WHERE part_number = 'AMB-230'"
        ).fetchone()["id"]
        connection.commit()
        return int(product_id)
    finally:
        connection.close()


def _conflicts(db_path: Path) -> list[dict]:
    connection = _connect(db_path)
    try:
        return [dict(row) for row in connection.execute(
            "SELECT field_key, claim_ids, resolved_at FROM claim_conflicts"
        ).fetchall()]
    finally:
        connection.close()


def _evidence_titles(db_path: Path) -> dict[int, str]:
    connection = _connect(db_path)
    try:
        rows = connection.execute(
            "SELECT e.id AS evidence_id, d.title AS title FROM evidence e "
            "JOIN document_versions dv ON dv.id = e.document_version_id "
            "JOIN documents d ON d.id = dv.document_id"
        ).fetchall()
        return {int(row["evidence_id"]): row["title"] for row in rows}
    finally:
        connection.close()


def run_profile(profile: str) -> dict:
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app

    temp_dir = Path(tempfile.mkdtemp(prefix=f"aiforgeiq-compare-{profile}-"))
    db_path = temp_dir / "db.sqlite"
    settings = Settings(_env_file=REPO_ROOT / ".env").model_copy(
        update={
            "llm_profile": profile,
            "jev_profile": "rule",
            "database_path": str(db_path),
            "upload_dir": str(temp_dir / "uploads"),
        }
    )
    if profile == "openrouter" and not settings.openrouter_api_key:
        raise SystemExit("OPENROUTER_API_KEY is not set; cannot run the model profile")

    corpus = REPO_ROOT / "Avonbrook"
    app = create_app(settings)
    recorder = UsageRecorder(app.state.llm_provider)
    app.state.llm_provider = recorder

    try:
        with TestClient(app) as client:
            product_id = _seed_product(db_path)
            uploaded: dict[str, dict] = {}
            for name in DOCUMENTS:
                path = corpus / name
                response = client.post(
                    "/api/documents/upload",
                    files={"file": (path.name, path.read_bytes())},
                    data={"product_id": str(product_id)},
                )
                if response.status_code != 201:
                    raise SystemExit(
                        f"[{profile}] upload failed for {name}: "
                        f"{response.status_code} {response.text}"
                    )
                uploaded[name] = response.json()

            queued = client.post(f"/api/products/{product_id}/process").json()[
                "queued_versions"
            ]
            deadline = time.monotonic() + 600
            pending = set(queued)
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
            status_by_version = {
                version["id"]: version["ingest_status"]
                for document in documents
                for version in document["versions"]
            }
            title_by_version = {
                version["id"]: document["title"]
                for document in documents
                for version in document["versions"]
            }
            claims = client.get(f"/api/products/{product_id}/claims").json()["claims"]

            trace_violations: list[dict] = []
            for claim in claims:
                evidence = client.get(
                    f"/api/claims/{claim['id']}/evidence"
                ).json()["evidence"]
                claim["_verbatim"] = " ".join(
                    unit["verbatim_text"] or "" for unit in evidence
                )
                claim["_title"] = title_by_version.get(
                    claim["source_document_version_id"], "?"
                )
                if not _traces(claim, claim["_verbatim"], evidence):
                    trace_violations.append(
                        {
                            "field_key": claim["field_key"],
                            "value": claim["value"],
                            "title": claim["_title"],
                        }
                    )

            conflicts = _conflicts(db_path)
            evidence_titles = _evidence_titles(db_path)
            calls = [
                {
                    **call,
                    "title": evidence_titles.get(
                        call["unit_ids"][0] if call["unit_ids"] else -1, "?"
                    ),
                }
                for call in recorder.calls
            ]
            return {
                "profile": profile,
                "provider": type(recorder.inner).__name__,
                "model": getattr(recorder.inner, "model", None),
                "statuses": status_by_version,
                "title_by_version": title_by_version,
                "claims": claims,
                "conflicts": conflicts,
                "violations": trace_violations,
                "calls": calls,
                "degraded": [
                    call for call in calls if call["degraded"] or call["error"]
                ],
            }
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _values(result: dict, field_key: str) -> list[str]:
    return sorted(
        str(claim["value"])
        for claim in result["claims"]
        if claim["field_key"] == field_key
    )


def _checks(result: dict) -> list[tuple[bool, str]]:
    claims = result["claims"]
    conflicts = result["conflicts"]
    mass = [claim for claim in claims if claim["field_key"] == "net_mass_kg"]
    gaps = {claim["field_key"] for claim in claims if claim["value"] is None}
    french = [
        claim
        for claim in claims
        if str(claim["_title"]).startswith("Fiche_technique")
    ]
    recycled = [c for c in french if c["field_key"] == "recycled_content"]
    overview = [
        claim
        for claim in claims
        if str(claim["_title"]).startswith("AMB_Series_Product_Overview")
    ]
    overview_materials = [
        claim for claim in overview if claim["field_key"] == "main_materials"
    ]
    return [
        (
            all(status == "complete" for status in result["statuses"].values()),
            f"all six versions complete ({sorted(set(result['statuses'].values()))})",
        ),
        (
            not result["violations"],
            f"every claim traces to verbatim evidence ({len(result['violations'])} untraceable)",
        ),
        (
            {"1.24", "1.42"} <= {str(claim["value"]) for claim in mass},
            f"both 1.24 and 1.42 kg claimed ({sorted({str(c['value']) for c in mass})})",
        ),
        (
            len([c for c in conflicts if c["field_key"] == "net_mass_kg"]) == 1,
            "exactly one unresolved net_mass_kg conflict",
        ),
        (
            {claim["field_key"] for claim in conflicts} == {"net_mass_kg"},
            f"no false conflicts elsewhere ({sorted(c['field_key'] for c in conflicts)})",
        ),
        (
            bool(mass) and all(claim["status"] == "needs_review" for claim in mass),
            "every competing mass claim is needs_review",
        ),
        (
            not any(claim["status"] == "verified" for claim in claims),
            "ingestion never verifies a claim",
        ),
        (
            {"carbon_footprint_per_part", "substances_of_concern"} <= gaps,
            f"[TBD] gaps surface ({sorted(gaps)})",
        ),
        (
            bool(recycled) and str(recycled[0]["value"]) in {"30", "30.0"},
            f"French typical recycled_content = 30 ({[str(c['value']) for c in recycled]})",
        ),
        (
            bool(recycled)
            and recycled[0]["evidence_scope"] == "supplier_typical"
            and "recycl\u00e9" in recycled[0]["_verbatim"],
            "French typical value scoped supplier_typical with accented verbatim evidence",
        ),
        (
            len(overview_materials) == 1
            and "6061-T6" in str(overview_materials[0]["value"]),
            f"overview contributes one AMB-230 material claim ({len(overview_materials)})",
        ),
        (
            not any(
                marker in str(claim["value"])
                for claim in overview
                for marker in OTHER_VARIANTS
            ),
            "no overview claim references another AMB variant",
        ),
        (len(claims) >= 25, f"claim count still substantial ({len(claims)})"),
    ]


def _report(results: list[dict]) -> None:
    baseline, model = results
    print(
        f"\nmodel run: {model['provider']} model={model['model']} "
        f"(deterministic run: {baseline['provider']})"
    )
    print("\n== per-document ==")
    header = f"{'document':40s} {'status':10s} {'claims':>7s} {'cost$':>9s} {'tok in/out':>13s}"
    print(f"{header}  |  model run")
    for title in sorted(set(baseline["title_by_version"].values())):
        # The two runs use separate databases, so versions are matched by title.
        base_claims = [c for c in baseline["claims"] if c["_title"] == title]
        model_claims = [c for c in model["claims"] if c["_title"] == title]
        model_versions = [
            version_id
            for version_id, name in model["title_by_version"].items()
            if name == title
        ]
        status = (
            model["statuses"].get(model_versions[0], "?")
            if model_versions
            else "?"
        )
        calls = [c for c in model["calls"] if c["title"] == title]
        cost = sum(float((call["usage"] or {}).get("cost") or 0) for call in calls)
        prompt = sum(int((call["usage"] or {}).get("prompt_tokens") or 0) for call in calls)
        completion = sum(
            int((call["usage"] or {}).get("completion_tokens") or 0) for call in calls
        )
        print(
            f"{title[:40]:40s} {status:10s} "
            f"{len(base_claims):>3d} -> {len(model_claims):<3d} "
            f"{cost:>8.5f} {prompt:>6d}/{completion:<7d}"
        )

    total_cost = sum(float((call["usage"] or {}).get("cost") or 0) for call in model["calls"])
    print(f"\ntotal model cost: ${total_cost:.4f} across {len(model['calls'])} extraction calls")

    print("\n== claims by field ==")
    base_counts = Counter(c["field_key"] for c in baseline["claims"])
    model_counts = Counter(c["field_key"] for c in model["claims"])
    print(f"{'field_key':30s} {'deterministic':>13s} {'openrouter':>10s}")
    for field_key in sorted(set(base_counts) | set(model_counts)):
        print(f"{field_key:30s} {base_counts[field_key]:>13d} {model_counts[field_key]:>10d}")
    print(
        f"{'TOTAL':30s} {len(baseline['claims']):>13d} {len(model['claims']):>10d}"
    )

    print("\n== net mass conflict ==")
    for result in results:
        label = result["profile"]
        mass = [
            c for c in result["claims"] if c["field_key"] == "net_mass_kg"
        ]
        conflicts = [
            c for c in result["conflicts"] if c["field_key"] == "net_mass_kg"
        ]
        print(
            f"{label:13s} claims={[(str(c['value']), c['status'], c['_title'][:28]) for c in mass]} "
            f"conflicts={len(conflicts)}"
        )

    print("\n== conflicts (all rows) ==")
    for result in results:
        label = result["profile"]
        rows = [conflict["field_key"] for conflict in result["conflicts"]]
        print(f"{label:13s} {rows or 'none'}")

    print("\n== lot-level recycled content ==")
    print(
        "note: the real fiche publishes only typical values; no per-lot rows "
        "exist in this corpus, so both runs emitting none is correct"
    )
    for result in results:
        label = result["profile"]
        lot = [
            (str(c["value"]), c["evidence_scope"], c["_title"][:28])
            for c in result["claims"]
            if c["field_key"] == "recycled_content"
            and c["evidence_scope"] == "supplier_lot"
        ]
        typical = [
            str(c["value"])
            for c in result["claims"]
            if c["field_key"] == "recycled_content"
            and c["evidence_scope"] == "supplier_typical"
        ]
        print(f"{label:13s} lot={lot or 'MISSING'} typical={typical}")

    print("\n== gaps ==")
    for result in results:
        label = result["profile"]
        gaps = sorted(
            c["field_key"] for c in result["claims"] if c["value"] is None
        )
        print(f"{label:13s} {gaps}")

    print("\n== values that do not trace to their evidence ==")
    for result in results:
        label = result["profile"]
        if not result["violations"]:
            print(f"{label:13s} none")
        for violation in result["violations"]:
            print(
                f"{label:13s} {violation['field_key']}={violation['value']!r} "
                f"({violation['title'][:32]})"
            )

    print("\n== value differences (same field, different value sets) ==")
    fields = sorted({c["field_key"] for c in baseline["claims"] + model["claims"]})
    differing = 0
    for field_key in fields:
        base_values = _values(baseline, field_key)
        model_values = _values(model, field_key)
        if base_values != model_values:
            differing += 1
            print(f"{field_key:28s} deterministic={base_values}")
            print(f"{'':28s} openrouter   ={model_values}")
    if not differing:
        print("none: identical field/value sets")

    print("\n== full claim listing ==")
    for result in results:
        print(f"\n-- {result['profile']} --")
        for claim in sorted(
            result["claims"],
            key=lambda item: (item["_title"], item["field_key"], str(item["value"])),
        ):
            print(
                f"{claim['_title'][:26]:26s} {claim['field_key']:26s} "
                f"{str(claim['value'])[:44]:44s} {claim['evidence_scope']:16s} "
                f"{claim['status']}"
            )

    print("\n== gate checks ==")
    base_checks = _checks(baseline)
    model_checks = _checks(model)
    for (base_ok, message), (model_ok, _) in zip(base_checks, model_checks):
        print(
            f"deterministic {'PASS' if base_ok else 'FAIL'}  "
            f"openrouter {'PASS' if model_ok else 'FAIL'}  {message}"
        )
    print(
        f"\ndeterministic: {sum(1 for ok, _ in base_checks if ok)}/{len(base_checks)} checks pass"
    )
    print(
        f"openrouter:    {sum(1 for ok, _ in model_checks if ok)}/{len(model_checks)} checks pass"
    )
    for call in model["degraded"]:
        print(
            f"degraded call on {call['title'][:40]}: "
            f"{str(call['error'])[:160]}"
        )


def main() -> int:
    corpus = REPO_ROOT / "Avonbrook"
    missing = [name for name in DOCUMENTS if not (corpus / name).is_file()]
    if missing:
        print("missing corpus documents: " + ", ".join(missing))
        return 1
    results = [run_profile("mock"), run_profile("openrouter")]
    _report(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
