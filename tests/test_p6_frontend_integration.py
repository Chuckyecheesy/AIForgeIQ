"""Phase 6 red baseline — the four frontend experiences exist and stay in their lanes.

P6's checkpoint is "full workflow usable from browser only"
(``specs/testing-and-acceptance.md``), and there is no JavaScript test runner in
this project, so the contract is pinned the same way ``tests/test_repo_skeleton.py``
pins the skeleton: on the route files themselves.

What is pinned here:

* ``/change`` (Change Impact Center) exists, reads ``GET /api/change-events`` and
  renders the investigation trace plus the impact report — the differentiator beat;
* the Buyer Passport (``/passport/<id>``) exists and calls **only** the public
  projection ``/api/passport/{public_id}``: no internal claims, products, research
  or change-event call path from the public page (AT-015 at the client edge).
  The route is ``app/passport/page.tsx`` keyed by ``?public_id=``: a static export
  cannot produce a dynamic segment, so the CloudFront Function rewrites
  ``/passport/<id>`` onto it and the printed URL never changes (D-070);
* ``/`` (Knowledge Workspace) renders the processing-activity strip
  (``ingest_status``) and the R16 Ask box through the shared API client, including
  the search-parity view when the provider is off (``provider_off``).

Nothing here is implemented in this commit: this is the failing contract P6's
implementation has to satisfy.
"""

from __future__ import annotations

from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


def _read(relative: str) -> str:
    path = FRONTEND / relative
    assert path.is_file(), f"missing frontend route {path.relative_to(FRONTEND)}"
    return path.read_text(encoding="utf-8")


def test_change_impact_center_route_renders_trace_and_report():
    text = _read("app/change/page.tsx")
    assert "/api/change-events" in text
    # The trace (tool call → iteration) and the report are both rendered: the
    # Change Impact Center shows the agent's reading, not just its conclusion.
    assert "iterations" in text
    assert "impact_report" in text


def test_buyer_passport_route_consumes_only_the_public_projection():
    # The file that serves /passport/<id> after the static-export change (D-070).
    # Inspecting the deleted dynamic route is how this suite went red while CI
    # reported "missing frontend route" rather than a broken page.
    text = _read("app/passport/page.tsx")
    assert "/api/passport/" in text
    for internal in ("/api/claims", "/api/products", "/api/search", "/api/change-events"):
        assert internal not in text, f"public passport page must not call {internal}"


def test_workspace_renders_processing_activity_and_the_ask_box():
    workspace = _read("app/page.tsx")
    assert "ingest_status" in workspace, "the processing-activity strip belongs on /"
    assert "api.ask(" in workspace, "the Ask box asks through the shared API client"

    client = _read("lib/api.ts")
    assert "/api/ask" in client
    # Degraded parity in the UI: provider off renders the search-parity view.
    assert "provider_off" in workspace
