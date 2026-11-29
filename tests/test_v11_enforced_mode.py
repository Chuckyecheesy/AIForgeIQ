"""``TENANCY_MODE=enforced`` — every operator route requires a principal.

``demo`` is the V0 principal: single tenant, no auth. ``enforced`` is what V1.1b
deploys, and its contract is absolute: with no resolver configured, no operator
request is served. This module walks the whole registered ``/api`` surface and
asserts 401 for each operator route, while the public passport and health
endpoints stay reachable.

The request table is triples of (method, concrete url, body/files). It is also
compared against the app's own route list, so adding a route without adding a
case here fails the suite rather than silently escaping the check.
"""

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.main import create_app

#: (method, concrete url, kwargs, route template the app registers)
OPERATOR_REQUESTS = [
    ("GET", "/api/documents", {}, "/api/documents"),
    (
        "POST",
        "/api/documents/upload",
        {"files": {"file": ("spec.pdf", b"%PDF-1.4 test")}},
        "/api/documents/upload",
    ),
    (
        "POST",
        "/api/documents/presign",
        {"json": {"filename": "spec.pdf", "sha256": "0" * 64, "size_bytes": 16}},
        "/api/documents/presign",
    ),
    ("POST", "/api/products/1/process", {}, "/api/products/{product_id}/process"),
    ("GET", "/api/search", {}, "/api/search"),
    ("POST", "/api/ask", {"json": {"product_id": 1, "question": "recycled?"}}, "/api/ask"),
    ("GET", "/api/dashboard", {}, "/api/dashboard"),
    ("GET", "/api/research", {}, "/api/research"),
    (
        "POST",
        "/api/research",
        {"json": {"query": "recycled content", "product_id": 1}},
        "/api/research",
    ),
    (
        "POST",
        "/api/research/sources/1/claims",
        {
            "json": {
                "field_key": "recycled_content",
                "value": 30,
                "product_id": 1,
            }
        },
        "/api/research/sources/{evidence_id}/claims",
    ),
    ("GET", "/api/evidence", {}, "/api/evidence"),
    ("GET", "/api/products/1/claims", {}, "/api/products/{product_id}/claims"),
    ("GET", "/api/claims/1/evidence", {}, "/api/claims/{claim_id}/evidence"),
    (
        "POST",
        "/api/claims",
        {"json": {"product_id": 1, "field_key": "recycled_content", "value": 30}},
        "/api/claims",
    ),
    ("POST", "/api/claims/1/approve", {}, "/api/claims/{claim_id}/approve"),
    ("POST", "/api/claims/1/reject", {}, "/api/claims/{claim_id}/reject"),
    ("POST", "/api/claims/1/edit", {}, "/api/claims/{claim_id}/edit"),
    ("POST", "/api/claims/1/override", {}, "/api/claims/{claim_id}/override"),
    (
        "POST",
        "/api/claims/1/request-evidence",
        {},
        "/api/claims/{claim_id}/request-evidence",
    ),
    ("POST", "/api/claims/1/defer", {}, "/api/claims/{claim_id}/defer"),
    (
        "POST",
        "/api/claims/1/evidence/1/assessment",
        {"json": {"assessment": "supports"}},
        "/api/claims/{claim_id}/evidence/{evidence_id}/assessment",
    ),
    (
        "POST",
        "/api/claim-conflicts/1/resolve",
        {"json": {"approved_claim_id": 1, "operator_reason": "superseded"}},
        "/api/claim-conflicts/{conflict_id}/resolve",
    ),
    ("GET", "/api/claim-conflicts", {}, "/api/claim-conflicts"),
    ("GET", "/api/approval-records", {}, "/api/approval-records"),
    (
        "POST",
        "/api/products/1/recalculate",
        {},
        "/api/products/{product_id}/recalculate",
    ),
    ("GET", "/api/products/1", {}, "/api/products/{product_id}"),
    ("GET", "/api/products/1/passport", {}, "/api/products/{product_id}/passport"),
    (
        "POST",
        "/api/products/1/passport/publish",
        {},
        "/api/products/{product_id}/passport/publish",
    ),
    ("GET", "/api/change-events", {}, "/api/change-events"),
    (
        "POST",
        "/api/change-events",
        {"json": {"product_id": 1, "field_key": "recycled_content", "claim_ids": [1]}},
        "/api/change-events",
    ),
    ("GET", "/api/change-events/1", {}, "/api/change-events/{change_event_id}"),
    (
        "POST",
        "/api/change-events/1/resolve",
        {"json": {"reason": "acknowledged"}},
        "/api/change-events/{change_event_id}/resolve",
    ),
    (
        "GET",
        "/api/change-events/1/agent-runs",
        {},
        "/api/change-events/{change_event_id}/agent-runs",
    ),
    (
        "POST",
        "/api/change-events/1/investigate",
        {},
        "/api/change-events/{change_event_id}/investigate",
    ),
    (
        "POST",
        "/api/change-events/1/apply",
        {},
        "/api/change-events/{change_event_id}/apply",
    ),
    ("GET", "/api/calculations", {}, "/api/calculations"),
    ("GET", "/api/calculations/1", {}, "/api/calculations/{calculation_id}"),
    (
        "POST",
        "/api/calculations/1/approve",
        {},
        "/api/calculations/{calculation_id}/approve",
    ),
    ("GET", "/api/reconciliation-assessments", {}, "/api/reconciliation-assessments"),
    (
        "GET",
        "/api/reconciliation-assessments/1",
        {},
        "/api/reconciliation-assessments/{assessment_id}",
    ),
]

#: Deliberately reachable without a principal: the passport token is its own
#: authorization, and health has no data.
PUBLIC_ROUTES = {
    ("GET", "/api/health"),
    ("GET", "/api/passport/{public_id}"),
    ("GET", "/api/passport/{public_id}/qr.png"),
}


def _enforced_client() -> TestClient:
    # A provider URL is part of enforced mode by construction (D-100): the
    # resolver is installed, and a request without a token is still refused.
    return TestClient(
        create_app(
            Settings(
                _env_file=None,
                tenancy_mode="enforced",
                supabase_url="https://example.supabase.co",
            )
        )
    )


def _route_pairs(app) -> set[tuple[str, str]]:
    """Every registered /api path and method, from the app's own schema."""
    pairs: set[tuple[str, str]] = set()
    for path, operations in app.openapi().get("paths", {}).items():
        if not path.startswith("/api"):
            continue
        for method in operations:
            if method.upper() in {"HEAD", "OPTIONS"}:
                continue
            pairs.add((method.upper(), path))
    return pairs


def test_the_request_table_covers_every_registered_api_route():
    with _enforced_client() as client:
        declared = {(method, template) for method, _, _, template in OPERATOR_REQUESTS}
        assert _route_pairs(client.app) == declared | PUBLIC_ROUTES, (
            "a route was added or removed without an enforced-mode case"
        )


def test_every_operator_route_refuses_without_a_principal():
    with _enforced_client() as client:
        for method, url, kwargs, template in OPERATOR_REQUESTS:
            response = client.request(method, url, **kwargs)
            assert response.status_code == 401, (
                f"{method} {template} answered {response.status_code} with no "
                f"principal: {response.text}"
            )


def test_public_passport_and_health_stay_reachable_without_a_principal():
    with _enforced_client() as client:
        assert client.get("/api/health").status_code == 200
        # No such passport: 404, not 401 — the route is tenant-independent and
        # the token is what authorizes it.
        assert client.get("/api/passport/does-not-exist").status_code == 404
