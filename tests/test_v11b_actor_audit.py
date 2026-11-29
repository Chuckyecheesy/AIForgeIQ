"""V1.1b: a decision names the session that made it (AT-017, audit).

V0 had no accounts, so every audit row said ``operator``. With a resolved
session the row must name that person: a reviewer's approval signed with
someone else's name in the body is a false audit entry, and the server is the
only place that can prevent it.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.app import review as review_module
from backend.app.authn import TokenClaims, TokenError, build_resolver
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.models import Manufacturer, Membership, Product
from backend.app.tenancy import Principal, actor_for

TOKENS = {
    "alice": TokenClaims("subject-alice", "alice@example.com"),
    "bob": TokenClaims("subject-bob", "bob@example.com"),
    "carol": TokenClaims("subject-carol", "carol@example.com"),
}


def _verify(token: str) -> TokenClaims:
    try:
        return TOKENS[token]
    except KeyError:
        raise TokenError("unknown token") from None


def _auth(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    # Enforced mode pairs with a provider (D-100); the resolver below is local.
    app = create_app(
        Settings(
            _env_file=None,
            tenancy_mode="enforced",
            supabase_url="https://example.supabase.co",
        )
    )
    app.state.principal_resolver = build_resolver(app.state.session_factory, _verify)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def tenant(client):
    """One manufacturer with two admins and one reviewer, and one product."""
    session = client.app.state.session_factory()
    try:
        manufacturer = Manufacturer(name="Avonbrook Precision Works (Example) Inc.")
        session.add(manufacturer)
        session.flush()
        for token, role in (
            ("subject-alice", "manufacturer-admin"),
            ("subject-bob", "manufacturer-admin"),
            ("subject-carol", "reviewer"),
        ):
            session.add(
                Membership(
                    user_subject=token,
                    manufacturer_id=manufacturer.id,
                    role=role,
                    email=TOKENS[token.split("-", 1)[1]].email,
                )
            )
        product = Product(
            manufacturer_id=manufacturer.id,
            part_number="AMB-230",
            name="TIG-welded aluminium sensor bracket",
        )
        session.add(product)
        session.commit()
        return int(product.id)
    finally:
        session.close()


def _claim(client, token: str, product_id: int, value: str = "1.42") -> int:
    response = client.post(
        "/api/claims",
        json={
            "product_id": product_id,
            "field_key": "net_mass_kg",
            "value": value,
            "evidence_scope": "product_level",
        },
        headers=_auth(token),
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _records(client, token: str, product_id: int) -> dict[int, str]:
    response = client.get(
        f"/api/approval-records?product_id={product_id}", headers=_auth(token)
    )
    assert response.status_code == 200, response.text
    return {
        int(row["claim_id"]): row["actor"]
        for row in response.json()["approval_records"]
        if row.get("claim_id") is not None
    }


def test_two_sessions_are_recorded_as_two_actors(client, tenant):
    alice_claim = _claim(client, "alice", tenant, "1.42")
    bob_claim = _claim(client, "bob", tenant, "1.43")

    assert (
        client.post(f"/api/claims/{alice_claim}/approve", json={}, headers=_auth("alice")).status_code
        == 200
    )
    assert (
        client.post(f"/api/claims/{bob_claim}/approve", json={}, headers=_auth("bob")).status_code
        == 200
    )

    actors = _records(client, "alice", tenant)
    assert actors[alice_claim] == "alice@example.com"
    assert actors[bob_claim] == "bob@example.com"
    assert set(actors.values()) == {"alice@example.com", "bob@example.com"}


def test_the_body_cannot_sign_someone_elses_name(client, tenant):
    claim_id = _claim(client, "alice", tenant)

    response = client.post(
        f"/api/claims/{claim_id}/approve",
        json={"actor": "operator", "human_name": "Someone Else"},
        headers=_auth("alice"),
    )

    assert response.status_code == 200, response.text
    # The session is the identity; the body's actor is not evidence of anything.
    assert _records(client, "alice", tenant)[claim_id] == "alice@example.com"


def test_a_reviewer_is_recorded_as_the_reviewer(client, tenant):
    claim_id = _claim(client, "carol", tenant)

    response = client.post(
        f"/api/claims/{claim_id}/approve", json={}, headers=_auth("carol")
    )

    assert response.status_code == 200, response.text
    assert _records(client, "alice", tenant)[claim_id] == "carol@example.com"


def test_publication_passes_the_session_identity(client, tenant, monkeypatch):
    """The publish route hands the publisher to the record, not the body's actor."""
    seen: dict[str, object] = {}

    def fake_publish(session, product, *, actor=None, base_url=""):
        seen["actor"] = actor
        return SimpleNamespace(
            version_no=1,
            public_id="abc123",
            published_at=None,
            published_by=actor,
            payload={},
        )

    monkeypatch.setattr(review_module, "publish_passport", fake_publish)

    response = client.post(
        f"/api/products/{tenant}/passport/publish",
        json={"actor": "someone-else"},
        headers=_auth("alice"),
    )

    assert response.status_code == 201, response.text
    assert seen["actor"] == "alice@example.com"


def test_agent_actors_are_still_refused():
    """AT-016 survives: an agent name never becomes a human approval."""
    with pytest.raises(review_module.ReviewError) as caught:
        review_module.ensure_human_actor("agent:planner")
    assert caught.value.status_code == 403

    # Where there is no session to name (V0 demo mode), the body's actor still
    # reaches that guard unchanged — so the refusal still happens.
    demo = Principal(tenant_id=1, role="manufacturer-admin", name="operator")
    assert actor_for(demo, "agent:planner") == "agent:planner"
    assert actor_for(demo, "operator") == "operator"


def test_a_session_identity_wins_over_the_body():
    session_principal = Principal(
        tenant_id=1, role="manufacturer-admin", name="alice@example.com", source="session"
    )
    assert actor_for(session_principal, "operator") == "alice@example.com"
    assert actor_for(session_principal, None) == "alice@example.com"
    # A principal with no name at all falls back rather than recording "".
    unnamed = Principal(tenant_id=1, role="manufacturer-admin", name="", source="session")
    assert actor_for(unnamed, "operator") == "operator"
