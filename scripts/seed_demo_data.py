"""Seed the configured database with the whole operator story (V1 demo data).

What it produces, for the seeded manufacturer and its AMB-230 product:

* the seven-document corpus ingested through the real upload/ingest path, plus
  the parked noise file, so the Knowledge Workspace has documents, evidence
  units and claims;
* the deterministic reconciliation conflicts (net mass, cast origin) and the
  human approval of one claim per passport block;
* the purchase line items and the deterministic calculations (carbon per part,
  material cost, sourcing share);
* a published passport version with its stable public_id — the buyer surface;
* a second version of the product spec sheet, which opens a change event for the
  Change Impact Center;
* one external research run, so the External Research surface has a run and its
  evidence (it degrades to ``provider_off`` when no provider answers).

Why TestClient: the data must arrive through the API, so every row keeps the
provenance a real upload/approval has. The app instance runs in demo tenancy (no
provider) because this is local seeding, not a tenant request; the rows still
carry the seeded manufacturer, so a signed-in operator of that tenant sees them.

Re-runnable: an upload whose bytes are already stored answers
``already_ingested`` and is skipped, approvals and the conflict resolution are
guarded by their current state, and the change-event upload is skipped once its
bytes exist. Publishing again creates a new passport version, which is a
legitimate repeat.

    uv run --project backend python scripts/seed_demo_data.py

``SEED_LLM_PROFILE`` overrides the extraction profile; the default is ``mock``
so seeding costs nothing and is deterministic.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

CORPUS = REPO_ROOT / "Avonbrook"
TERMINAL = {"complete", "failed", "unparseable", "parked"}

DOCUMENTS = [
    "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf",
    "04_Engineering/Drawings/AMB-230-D01_RevA.pdf",
    "04_Engineering/BOMs/AMB_Series_Engineering_BOMs_2026.xlsx",
    "03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf",
    "03_Purchasing/Alumarel_FR/Certificat_usine_CU-25-0187.pdf",
    "05_Trade/EU_DPP/DPP_Data_Draft_AMB-230_Paul.xlsx",
    "04_Engineering/Specs/AMB_Series_Product_Overview.pdf",
]
NOISE = "99_Misc/Fantasy_Hockey_Pool_2025-26.xlsx"
REVISION = "04_Engineering/Specs/AMB-230_Product_Spec_Sheet.pdf"

# A second manufacturer, so tenant isolation can be shown on real rows rather
# than only in fixtures. Its one document is a public supplier datasheet: the
# same bytes the first tenant holds, which is legal precisely because version
# uniqueness is per tenant (D-075) and the stored key is tenant-prefixed (D-076).
SECOND_TENANT_NAME = "Northline Instruments (Example) Ltd."
SECOND_PART_NUMBER = "NLI-410"
SECOND_DOCUMENT = "03_Purchasing/Alumarel_FR/Fiche_technique_6061-T6_rev2025.pdf"


def text(value) -> str:
    return "" if value is None else str(value).strip()


def wait_for_ingestion(client, version_ids: list[int], timeout: float = 240.0) -> dict:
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
            time.sleep(0.1)
    return statuses


def wait_for_all(client, timeout: float = 240.0) -> dict:
    """Wait until every stored version is terminal, not only the new uploads.

    A re-run finds the corpus already ingested and may still have to finish a
    version an earlier run left queued, so the drain is drained again and the
    whole corpus is watched rather than just this run's ids.
    """
    deadline = time.monotonic() + timeout
    statuses: dict[int, str] = {}
    while time.monotonic() < deadline:
        documents = client.get("/api/documents").json()["documents"]
        statuses = {
            version["id"]: version["ingest_status"]
            for document in documents
            for version in document["versions"]
        }
        if all(status in TERMINAL for status in statuses.values()):
            return statuses
        time.sleep(0.2)
    return statuses


def upload(client, relative: str, product_id: int, payload: bytes | None = None, filename: str | None = None):
    path = CORPUS / relative
    response = client.post(
        "/api/documents/upload",
        files={"file": (filename or path.name, payload if payload is not None else path.read_bytes())},
        data={"product_id": str(product_id)},
    )
    return response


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


def approve(client, claim: dict | None) -> bool:
    if claim is None or claim["status"] == "verified":
        return False
    response = client.post(f"/api/claims/{claim['id']}/approve", json={"actor": "operator"})
    if response.status_code != 200:
        raise RuntimeError(f"approve #{claim['id']} failed: {response.status_code} {response.text}")
    return True


def open_conflict(session_factory, product_id: int, field_key: str):
    from sqlalchemy import select

    from backend.app.models import ClaimConflict

    with session_factory() as session:
        return session.scalars(
            select(ClaimConflict)
            .where(
                ClaimConflict.product_id == product_id,
                ClaimConflict.field_key == field_key,
                ClaimConflict.resolved_at.is_(None),
            )
            .order_by(ClaimConflict.id)
        ).first()


def seed_documents(client, product_id: int) -> None:
    print("== documents and evidence ==")
    version_ids: list[int] = []
    for relative in DOCUMENTS:
        response = upload(client, relative, product_id)
        if response.status_code == 201:
            version_ids.append(response.json()["version_id"])
            print(f"   uploaded {Path(relative).name} -> version {version_ids[-1]}")
        elif response.status_code == 200 and response.json().get("result") == "already_ingested":
            print(f"   already ingested: {Path(relative).name}")
        else:
            raise RuntimeError(f"upload {relative}: {response.status_code} {response.text}")

    noise = upload(client, NOISE, product_id)
    if noise.status_code == 201:
        version_ids.append(noise.json()["version_id"])

    client.post(f"/api/products/{product_id}/process")
    statuses = wait_for_all(client)
    done = sum(1 for value in statuses.values() if value == "complete")
    print(f"   ingestion finished: {done} complete, statuses={statuses}")


def seed_review(client, product_id: int) -> None:
    print("== review: approvals, conflict, calculations ==")
    listing = claims(client, product_id)
    print(f"   claims extracted: {len(listing)}")

    approved = 0
    for field in ("product_name", "country_of_manufacture", "recycled_content"):
        approved += approve(client, pick(listing, field))
    materials = pick(listing, "main_materials", "6061-T6") or pick(listing, "main_materials")
    carbon = pick(listing, "carbon_footprint_per_kg", "2.1")
    approved += approve(client, materials)
    approved += approve(client, carbon)
    print(f"   claims approved this run: {approved}")

    session_factory = client.app.state.session_factory
    conflict = open_conflict(session_factory, product_id, "net_mass_kg")
    if conflict is not None and conflict.claim_ids:
        heavy = pick(listing, "net_mass_kg", "1.42")
        light = pick(listing, "net_mass_kg", "1.24")
        if heavy and light:
            resolved = client.post(
                f"/api/claim-conflicts/{conflict.id}/resolve",
                json={
                    "approved_claim_id": heavy["id"],
                    "rejected_claim_ids": [light["id"]],
                    "operator_reason": "spec sheet p.1 states 1.42 kg; the draft is superseded",
                    "actor": "operator",
                },
            )
            print(f"   mass conflict resolved: {resolved.status_code}")
    else:
        print("   mass conflict already resolved")

    if pick(listing, "material_name") is None:
        for field, value in [
            ("material_name", "6061-T6 angle"),
            ("material_quantity", 120),
            ("material_unit_price", 10),
            ("material_currency", "USD"),
            ("material_country", "Canada"),
        ]:
            response = client.post(
                "/api/claims",
                json={
                    "product_id": product_id,
                    "field_key": field,
                    "value": value,
                    "evidence_scope": "product_level",
                },
            )
            if response.status_code != 201:
                raise RuntimeError(f"manual {field}: {response.status_code} {response.text}")
        print("   purchase line items entered")

    recalculated = client.post(f"/api/products/{product_id}/recalculate")
    rows = client.get(f"/api/calculations?product_id={product_id}").json()["calculations"]
    approved_calcs = [row for row in rows if row["status"] == "approved"]
    print(f"   recalculate: {recalculated.status_code}, approved calculations: {len(approved_calcs)}")


def seed_passport(client, product_id: int) -> dict | None:
    print("== passport ==")
    product = client.get(f"/api/products/{product_id}").json()
    public_id = product.get("public_id")
    if public_id:
        existing = client.get(f"/api/passport/{public_id}")
        if existing.status_code == 200:
            body = existing.json()
            print(
                f"   already published v{body.get('version')} · public_id {public_id} · "
                f"/passport/{public_id}"
            )
            return body
    response = client.post(
        f"/api/products/{product_id}/passport/publish", json={"actor": "operator"}
    )
    if response.status_code != 201:
        print(f"   publish refused: {response.status_code} {response.text[:300]}")
        return None
    payload = response.json()["payload"]
    public_id = payload["public_id"]
    public = client.get(f"/api/passport/{public_id}")
    print(
        f"   published v{response.json()['version_no']} · public_id {public_id} · "
        f"buyer projection {public.status_code} · /passport/{public_id}"
    )
    return payload


def seed_change_event(client, product_id: int) -> None:
    print("== change impact ==")
    documents = client.get("/api/documents").json()["documents"]
    target = next(
        (doc for doc in documents if doc["title"] == "AMB-230_Product_Spec_Sheet"), None
    )
    if target is None:
        print("   spec sheet not ingested, skipping")
        return
    if len(target["versions"]) > 1:
        print("   a revised version already exists")
        return
    path = CORPUS / REVISION
    # Same logical document, different bytes: one appended PDF comment line is
    # enough to make a new immutable version without changing the content.
    revised = path.read_bytes() + b"\n% revised for change-impact seeding\n"
    response = upload(client, REVISION, product_id, payload=revised)
    if response.status_code == 200 and response.json().get("result") == "already_ingested":
        print("   revision already ingested")
        return
    if response.status_code == 200 and response.json().get("result") == "needs_confirmation":
        matched = next(
            (
                entry
                for entry in response.json()["matched_documents"]
                if entry["document_id"] == target["id"]
            ),
            None,
        )
        if matched is None:
            print("   no matching document for the revision, skipping")
            return
        confirmed = client.post(
            "/api/documents/upload",
            files={"file": (path.name, revised)},
            data={
                "product_id": str(product_id),
                "same_logical_document_id": str(matched["document_id"]),
                "confirm_as_new_version": "true",
            },
        )
        if confirmed.status_code != 201:
            print(f"   revision refused: {confirmed.status_code} {confirmed.text[:200]}")
            return
        version_id = confirmed.json()["version_id"]
        # An upload only queues a version; the drain endpoint is what ingests
        # it (the same contract the operator surface uses).
        client.post(f"/api/products/{product_id}/process")
        wait_for_ingestion(client, [version_id])
        events = client.get(f"/api/change-events?product_id={product_id}").json()["change_events"]
        latest = events[0] if events else None
        print(
            f"   version {version_id} stored · change event "
            f"#{latest['id'] if latest else '?'} ({latest['status'] if latest else 'none'})"
        )
    else:
        print(f"   revision upload answered {response.status_code}: {response.text[:200]}")


def seed_research(client, product_id: int, timeout_seconds: float = 120.0) -> None:
    """Run one provider query with a hard wall-clock bound.

    The provider is a third party: its own per-fetch timeout bounds one page, not
    a run that rotates backends or retries, and a seeding script must not wait on
    it forever. SIGALRM interrupts the wait in the main thread — the request
    keeps running in the app's worker, which is fine here because the process
    exits when seeding ends.
    """
    import signal

    print("== external research ==")

    def _expire(signum, frame):  # signal handler signature
        raise TimeoutError(f"research did not answer within {timeout_seconds:.0f}s")

    previous = signal.signal(signal.SIGALRM, _expire)
    signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
    try:
        response = client.post(
            "/api/research",
            json={
                "query": "6061-T6 aluminium recycled content declaration origin France",
                "product_id": product_id,
                "topic": "origin",
                "max_results": 2,
                "provider": "auto",
            },
        )
    except TimeoutError as exc:
        print(f"   {exc}; continuing without a research run")
        return
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    if response.status_code != 200:
        print(f"   research refused: {response.status_code} {response.text[:300]}")
        return
    body = response.json()
    created = body.get("created_documents") or 0
    reused = body.get("reused_documents") or 0
    print(
        f"   run #{body.get('research_run_id')} · result {body.get('result')} · "
        f"sources {len(body.get('sources') or [])} · new documents {created} · reused {reused}"
    )


def verify(client, product_id: int, passport: dict | None) -> list[str]:
    """Read every surface the frontend calls, from the seeded rows."""
    print("== surface checks ==")
    failures: list[str] = []

    def check(label: str, condition: bool, detail: str = "") -> None:
        print(("   PASS  " if condition else "   FAIL  ") + label + (f" — {detail}" if detail else ""))
        if not condition:
            failures.append(label)

    def body_of(path: str):
        response = client.get(path)
        try:
            return response, response.json()
        except ValueError:
            return response, {}

    response, body = body_of("/api/dashboard")
    products = body.get("products") or []
    check(
        "workspace · /api/dashboard",
        response.status_code == 200 and bool(products),
        f"products={len(products)}",
    )

    response, body = body_of(f"/api/products/{product_id}")
    check(
        "workspace · product summary",
        response.status_code == 200 and bool(body.get("total_fields")),
        f"verified {body.get('verified_fields')}/{body.get('total_fields')} fields, "
        f"{body.get('completeness_pct')}% complete, conflicts={body.get('open_conflicts')}",
    )

    response, body = body_of("/api/documents")
    documents = body.get("documents") or []
    versions = [version for document in documents for version in document["versions"]]
    check(
        "workspace · documents",
        response.status_code == 200 and len(documents) >= 8,
        f"documents={len(documents)} versions={len(versions)}",
    )

    response, body = body_of(f"/api/products/{product_id}/claims")
    listing = body.get("claims") or []
    check("evidence · claims", response.status_code == 200 and len(listing) >= 30, f"claims={len(listing)}")

    response, body = body_of(f"/api/claim-conflicts?product_id={product_id}")
    conflicts = body.get("claim_conflicts") or []
    check(
        "evidence · conflicts",
        response.status_code == 200 and bool(conflicts),
        f"conflicts={len(conflicts)}",
    )

    response, body = body_of(f"/api/reconciliation-assessments?product_id={product_id}")
    assessments = body.get("reconciliation_assessments") or []
    check(
        "evidence · reconciliation assessments",
        response.status_code == 200 and bool(assessments),
        f"assessments={len(assessments)}",
    )

    response, body = body_of(f"/api/calculations?product_id={product_id}")
    calculations = body.get("calculations") or []
    approved = [row for row in calculations if row.get("status") == "approved"]
    check(
        "evidence · calculations",
        response.status_code == 200 and bool(approved),
        f"approved={len(approved)} of {len(calculations)}",
    )

    response, body = body_of(f"/api/evidence?product_id={product_id}&limit=5")
    units = body.get("evidence_units") or []
    check(
        "evidence · evidence picker",
        response.status_code == 200 and bool(units),
        f"units={len(units)}",
    )

    response, body = body_of(f"/api/search?q=aluminium&product_id={product_id}")
    results = body.get("results") or []
    check("evidence · hybrid search", response.status_code == 200 and bool(results), f"results={len(results)}")

    response, body = body_of(f"/api/change-events?product_id={product_id}")
    events = body.get("change_events") or []
    check(
        "change · change events",
        response.status_code == 200 and bool(events),
        f"events={len(events)}" + (f" (latest {events[0].get('status')})" if events else ""),
    )

    response, body = body_of("/api/research")
    runs = body.get("runs") or []
    check("research · listing", response.status_code == 200 and bool(runs), f"runs={len(runs)}")

    public_id = (passport or {}).get("public_id")
    if public_id:
        response, body = body_of(f"/api/passport/{public_id}")
        blocks = body.get("blocks") or {}
        check(
            "buyer · public passport",
            response.status_code == 200 and bool(blocks),
            f"public_id={public_id} blocks={len(blocks)}",
        )
        qr = client.get(f"/api/passport/{public_id}/qr.png")
        check(
            "buyer · passport QR",
            qr.status_code == 200 and qr.headers.get("content-type", "").startswith("image/png"),
            f"{qr.headers.get('content-type')} {len(qr.content)} bytes",
        )
    else:
        check("buyer · public passport", False, "no published passport")

    return failures


def ensure_second_tenant(settings) -> tuple[int, int]:
    """The second manufacturer and its product: scaffolding, not content.

    Like ``run_seed``'s rows, these two records are identity the seed owns; every
    claim, evidence unit and approval below still arrives through the API.
    """
    from sqlalchemy import select

    from backend.app.db import make_engine, make_session_factory
    from backend.app.models import Manufacturer, Product

    engine = make_engine(settings.database_path, settings.database_url)
    try:
        with make_session_factory(engine)() as session:
            manufacturer = session.scalars(
                select(Manufacturer).where(Manufacturer.name == SECOND_TENANT_NAME)
            ).first()
            if manufacturer is None:
                manufacturer = Manufacturer(
                    name=SECOND_TENANT_NAME, legal_address="Lachine, QC, Canada"
                )
                session.add(manufacturer)
                session.flush()
            product = session.scalars(
                select(Product).where(Product.part_number == SECOND_PART_NUMBER)
            ).first()
            if product is None:
                product = Product(
                    manufacturer_id=int(manufacturer.id),
                    part_number=SECOND_PART_NUMBER,
                    name="Stainless instrument housing",
                )
                session.add(product)
                session.flush()
            if int(product.manufacturer_id) != int(manufacturer.id):
                raise RuntimeError(
                    f"{SECOND_PART_NUMBER} already belongs to manufacturer "
                    f"{product.manufacturer_id}, not {manufacturer.id}"
                )
            session.commit()
            return int(manufacturer.id), int(product.id)
    finally:
        engine.dispose()


def tenant_resolver(manufacturer_id: int, name: str):
    """Act as one tenant, the way a resolved session would (never from input)."""
    from backend.app.tenancy import Principal

    def resolve(_request):
        return Principal(
            tenant_id=int(manufacturer_id),
            role="manufacturer-admin",
            name=name,
            source="session",
        )

    return resolve


def seed_second_tenant(client, settings) -> tuple[int, int]:
    """Give manufacturer 2 a document, evidence and one approved claim."""
    print("== second manufacturer (isolation fixture) ==")
    manufacturer_id, product_id = ensure_second_tenant(settings)
    print(f"   manufacturer {manufacturer_id} · product {product_id} ({SECOND_PART_NUMBER})")

    app = client.app
    previous = getattr(app.state, "principal_resolver", None)
    app.state.principal_resolver = tenant_resolver(manufacturer_id, "seed:second-tenant")
    try:
        response = upload(client, SECOND_DOCUMENT, product_id)
        if response.status_code == 201:
            print(f"   uploaded {Path(SECOND_DOCUMENT).name} -> version {response.json()['version_id']}")
        elif response.status_code == 200 and response.json().get("result") == "already_ingested":
            print(f"   already ingested: {Path(SECOND_DOCUMENT).name}")
        else:
            raise RuntimeError(
                f"upload {SECOND_DOCUMENT}: {response.status_code} {response.text}"
            )

        client.post(f"/api/products/{product_id}/process")
        statuses = wait_for_all(client)
        done = sum(1 for value in statuses.values() if value == "complete")
        print(f"   ingestion finished: {done} complete")

        listing = claims(client, product_id)
        # One human approval through the API, so the tenant owns a verified claim
        # (and therefore a row an isolation check can try to reach from outside).
        approved = approve(client, pick(listing, "product_name") or (listing[0] if listing else None))
        print(f"   claims: {len(listing)} · approved this run: {int(approved)}")
    finally:
        app.state.principal_resolver = previous
    return manufacturer_id, product_id


def verify_isolation(client, first_product: int, second: tuple[int, int]) -> list[str]:
    """The AT-017 property, on the seeded rows, through the API.

    Two server-resolved principals, no client-supplied tenant: each asks for the
    other's rows by id and must be told they do not exist.
    """
    print("== tenant isolation (seeded rows, server-resolved principals) ==")
    from backend.app.models import DocumentVersion, Product

    second_manufacturer, second_product = second
    failures: list[str] = []

    def check(label: str, condition: bool, detail: str = "") -> None:
        print(("   PASS  " if condition else "   FAIL  ") + label + (f" — {detail}" if detail else ""))
        if not condition:
            failures.append(label)

    app = client.app
    session = app.state.session_factory()
    try:
        first_manufacturer = int(session.get(Product, first_product).manufacturer_id)
        versions = session.query(DocumentVersion).all()
        second_ids = {
            int(row.id) for row in versions if int(row.manufacturer_id) == second_manufacturer
        }
        keys = {
            manufacturer: {
                row.storage_key or ""
                for row in versions
                if int(row.manufacturer_id) == manufacturer
            }
            for manufacturer in (first_manufacturer, second_manufacturer)
        }
    finally:
        session.close()

    previous = getattr(app.state, "principal_resolver", None)
    try:
        app.state.principal_resolver = tenant_resolver(second_manufacturer, "seed:second-tenant")
        check(
            "isolation · tenant 2 cannot read tenant 1's product",
            client.get(f"/api/products/{first_product}").status_code == 404,
        )
        check(
            "isolation · tenant 2 cannot list tenant 1's claims",
            client.get(f"/api/products/{first_product}/claims").status_code == 404,
        )
        check(
            "isolation · tenant 2 cannot search tenant 1's corpus",
            client.get(f"/api/search?q=aluminium&product_id={first_product}").status_code == 404,
        )
        second_listed = {
            version["id"]
            for document in client.get("/api/documents").json()["documents"]
            for version in document["versions"]
        }
        check(
            "isolation · tenant 2's document list holds only its own versions",
            bool(second_listed) and second_listed <= second_ids,
            f"tenant 2 sees {len(second_listed)} of its {len(second_ids)} version(s)",
        )

        app.state.principal_resolver = tenant_resolver(first_manufacturer, "seed:first-tenant")
        check(
            "isolation · tenant 1 cannot read tenant 2's product",
            client.get(f"/api/products/{second_product}").status_code == 404,
        )
        first_listed = {
            version["id"]
            for document in client.get("/api/documents").json()["documents"]
            for version in document["versions"]
        }
        check(
            "isolation · tenant 1's document list excludes tenant 2",
            not (first_listed & second_ids),
            f"tenant 1 sees {len(first_listed)} version(s), none of tenant 2's {len(second_ids)}",
        )
        # Two documented shapes (D-076): an upload is ``{tenant}/{version}_{file}``
        # and a web-research source is ``research/{tenant}/…``.
        def belongs_to(key: str, manufacturer_id: int) -> bool:
            return key.startswith((f"{manufacturer_id}/", f"research/{manufacturer_id}/"))

        check(
            "isolation · every stored key is tenant-prefixed",
            all(belongs_to(key, first_manufacturer) for key in keys[first_manufacturer])
            and all(belongs_to(key, second_manufacturer) for key in keys[second_manufacturer]),
            f"tenant 1 {len(keys[first_manufacturer])} key(s), "
            f"tenant 2 {len(keys[second_manufacturer])} key(s)",
        )
    finally:
        app.state.principal_resolver = previous
    return failures


def main() -> int:
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from backend.seed import run_seed

    settings = Settings().model_copy(
        update={
            # Seeding runs as the demo principal: these rows are data, not a
            # tenant request, and they still carry the seeded manufacturer.
            "tenancy_mode": "demo",
            "supabase_url": None,
            "llm_profile": os.environ.get("SEED_LLM_PROFILE", "mock"),
            # A third-party provider must not hold the seed run open.
            "web_research_timeout_seconds": 10,
            "web_research_max_results": 2,
        }
    )
    # Masked by Settings: the URL embeds the database password (D-080).
    print(f"seeding database: {settings.database_target}")
    run_seed(settings)

    with TestClient(create_app(settings)) as client:
        product_id = client.get("/api/products/1").json()["id"]
        seed_documents(client, product_id)
        seed_review(client, product_id)
        payload = seed_passport(client, product_id)
        seed_change_event(client, product_id)
        seed_research(client, product_id)
        second = seed_second_tenant(client, settings)

        documents = client.get("/api/documents").json()["documents"]
        listing = claims(client, product_id)
        print()
        print("== seeded state ==")
        print(f"   documents: {len(documents)}")
        print(f"   versions:  {sum(len(doc['versions']) for doc in documents)}")
        print(f"   claims:    {len(listing)}")
        if payload:
            print(f"   passport:  /passport/{payload['public_id']}")
            print(f"   buyer URL: {settings.public_base_url}/passport/{payload['public_id']}")
        print(
            f"   second tenant: manufacturer {second[0]} · product {second[1]} "
            f"({SECOND_PART_NUMBER})"
        )

        failures = verify(client, product_id, payload)
        failures += verify_isolation(client, product_id, second)

    print()
    if failures:
        print(f"SEED: FAIL ({len(failures)} surface check(s))")
        for label in failures:
            print(f"  - {label}")
        return 1
    print("SEED: PASS — every operator surface and the buyer passport answer from the seeded rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
