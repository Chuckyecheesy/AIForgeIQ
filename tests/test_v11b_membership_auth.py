"""V1.1b: a bearer token identifies, a membership row authorizes (AT-017).

The suite is network-free: tokens are signed locally and the JWKS client is a
stand-in for the provider's endpoint. What is asserted is the property that
matters — the token never supplies the tenant or the role, and a refusal is a
401/403/404 rather than a silently unscoped request.
"""

from __future__ import annotations

import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from backend.app import authn
from backend.app.authn import (
    SupabaseTokenVerifier,
    TokenClaims,
    TokenError,
    bearer_token,
    build_resolver,
    principal_for,
)
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.models import Manufacturer, Membership, Product
from backend.app.tenancy import READ_ONLY, REVIEWER

PROJECT_URL = "https://example.supabase.co"
ISSUER = f"{PROJECT_URL}/auth/v1"


# -- helpers -------------------------------------------------------------
class _SigningKey:
    def __init__(self, key):
        self.key = key


class _FakeJWKS:
    """Stands in for PyJWKClient: one public key, matched as the provider would."""

    def __init__(self, public_key):
        self.public_key = public_key

    def get_signing_key_from_jwt(self, _token):
        return _SigningKey(self.public_key)


def _sign(private_key, *, subject="subject-a", email="a@example.com", **overrides):
    import jwt

    now = int(time.time())
    payload = {
        "sub": subject,
        "email": email,
        "aud": "authenticated",
        "iss": ISSUER,
        "iat": now,
        "exp": now + 300,
    }
    payload.update(overrides)
    return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": "test"})


def _tenant(client, name, *, subject=None, role="manufacturer-admin", part_number=None):
    """One manufacturer (+ optional membership) and one product."""
    session = client.app.state.session_factory()
    try:
        manufacturer = Manufacturer(name=name)
        session.add(manufacturer)
        session.flush()
        if subject is not None:
            session.add(
                Membership(
                    user_subject=subject,
                    manufacturer_id=manufacturer.id,
                    role=role,
                    email=f"{subject}@example.com",
                )
            )
        product = Product(
            manufacturer_id=manufacturer.id,
            part_number=part_number or f"PN-{name.upper()}",
            name=f"{name} bracket",
        )
        session.add(product)
        session.commit()
        return int(manufacturer.id), int(product.id)
    finally:
        session.close()


TOKENS = {
    "token-a": TokenClaims("subject-a", "a@example.com"),
    "token-b": TokenClaims("subject-b", "b@example.com"),
    "token-r": TokenClaims("subject-r", "r@example.com"),
    "token-nomember": TokenClaims("subject-stranger", "stranger@example.com"),
}


def _verify(token: str) -> TokenClaims:
    try:
        return TOKENS[token]
    except KeyError:
        raise TokenError("unknown token") from None


@pytest.fixture
def scoped_client():
    from fastapi.testclient import TestClient

    # Enforced mode pairs with a provider (D-100); this fixture replaces the
    # resolver with a local verifier, so no network is involved.
    app = create_app(
        Settings(
            _env_file=None,
            tenancy_mode="enforced",
            supabase_url="https://example.supabase.co",
        )
    )
    app.state.principal_resolver = build_resolver(app.state.session_factory, _verify)
    with TestClient(app) as client:
        yield client


def _auth(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


# -- identity ------------------------------------------------------------
def test_no_token_is_401(scoped_client):
    for path in ("/api/dashboard", "/api/documents"):
        assert scoped_client.get(path).status_code == 401, path


def test_unknown_token_is_401(scoped_client):
    assert scoped_client.get("/api/dashboard", headers=_auth("forged")).status_code == 401


def test_token_without_membership_is_401(scoped_client):
    assert (
        scoped_client.get("/api/dashboard", headers=_auth("token-nomember")).status_code
        == 401
    )


def test_membership_supplies_the_tenant(scoped_client):
    _, product_a = _tenant(scoped_client, "Tenant A", subject="subject-a")
    _, product_b = _tenant(scoped_client, "Tenant B", subject="subject-b")

    dashboard = scoped_client.get("/api/dashboard", headers=_auth("token-a"))
    assert dashboard.status_code == 200, dashboard.text
    listed = {product["id"] for product in dashboard.json()["products"]}
    assert listed == {product_a}, listed

    assert (
        scoped_client.get(f"/api/products/{product_a}", headers=_auth("token-a")).status_code
        == 200
    )
    # A guessed id answers 404: no existence oracle across tenants.
    assert (
        scoped_client.get(f"/api/products/{product_b}", headers=_auth("token-a")).status_code
        == 404
    )


# -- roles ---------------------------------------------------------------
def test_read_only_cannot_write_or_publish(scoped_client):
    _, product_id = _tenant(scoped_client, "ReadOnly Co", subject="subject-r", role=READ_ONLY)
    headers = _auth("token-r")

    claim = scoped_client.post(
        "/api/claims",
        headers=headers,
        json={
            "product_id": product_id,
            "field_key": "net_mass_kg",
            "value": 1.2,
            "evidence_scope": "product_level",
            "actor": "read-only",
        },
    )
    assert claim.status_code == 403, claim.text

    publish = scoped_client.post(
        f"/api/products/{product_id}/passport/publish",
        headers=headers,
        json={"actor": "read-only", "human_name": "read-only"},
    )
    assert publish.status_code == 403, publish.text


def test_reviewer_may_write_but_not_publish(scoped_client):
    _, product_id = _tenant(scoped_client, "Review Co", subject="subject-b", role=REVIEWER)
    headers = _auth("token-b")

    claim = scoped_client.post(
        "/api/claims",
        headers=headers,
        json={
            "product_id": product_id,
            "field_key": "net_mass_kg",
            "value": 1.2,
            "evidence_scope": "product_level",
            "actor": "reviewer",
        },
    )
    # The exact code depends on the DPP field set; what must not happen is a
    # role refusal for a role that is allowed to write.
    assert claim.status_code not in (401, 403), claim.text

    publish = scoped_client.post(
        f"/api/products/{product_id}/passport/publish",
        headers=headers,
        json={"actor": "reviewer", "human_name": "reviewer"},
    )
    assert publish.status_code == 403, publish.text


# -- the token itself ----------------------------------------------------
def test_verifier_accepts_a_locally_signed_token():
    key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseTokenVerifier(PROJECT_URL, jwks_client=_FakeJWKS(key.public_key()))

    claims = verifier(_sign(key))

    assert claims == TokenClaims("subject-a", "a@example.com")


def test_verifier_rejects_wrong_audience():
    key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseTokenVerifier(PROJECT_URL, jwks_client=_FakeJWKS(key.public_key()))

    with pytest.raises(TokenError):
        verifier(_sign(key, aud="another-project"))


def test_verifier_rejects_expired_token():
    key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseTokenVerifier(PROJECT_URL, jwks_client=_FakeJWKS(key.public_key()))
    now = int(time.time())

    with pytest.raises(TokenError):
        verifier(_sign(key, iat=now - 600, exp=now - 300))


def test_a_bearer_helper_ignores_other_schemes():
    class _Request:
        def __init__(self, value):
            self.headers = {"authorization": value} if value else {}

    assert bearer_token(_Request("Bearer abc")) == "abc"
    assert bearer_token(_Request("Basic abc")) is None
    assert bearer_token(_Request("")) is None


def test_the_token_role_claim_cannot_grant_a_role(scoped_client):
    """A signed token claiming manufacturer-admin still resolves to the row's role."""
    key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseTokenVerifier(PROJECT_URL, jwks_client=_FakeJWKS(key.public_key()))

    _, product_id = _tenant(scoped_client, "Claim Co", subject="subject-c", role=READ_ONLY)
    token = _sign(key, subject="subject-c", role="manufacturer-admin")

    scoped_client.app.state.principal_resolver = build_resolver(
        scoped_client.app.state.session_factory, verifier
    )
    publish = scoped_client.post(
        f"/api/products/{product_id}/passport/publish",
        headers=_auth(token),
        json={"actor": "self", "human_name": "self"},
    )
    assert publish.status_code == 403, publish.text


def test_the_database_refuses_an_unknown_role(scoped_client):
    """A role outside the three is unrepresentable, not merely unhandled."""
    from sqlalchemy.exc import IntegrityError

    session = scoped_client.app.state.session_factory()
    try:
        manufacturer = Manufacturer(name="Odd Role Co")
        session.add(manufacturer)
        session.flush()
        session.add(
            Membership(
                user_subject="subject-odd",
                manufacturer_id=manufacturer.id,
                role="superuser",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        # And a subject with no row is no principal at all.
        assert principal_for(session, TokenClaims("subject-odd")) is None
    finally:
        session.close()


def test_build_resolver_returns_none_for_a_foreign_token(scoped_client):
    resolver = scoped_client.app.state.principal_resolver

    class _Request:
        def __init__(self, value):
            self.headers = {"authorization": value} if value else {}

    assert resolver(_Request("")) is None
    assert resolver(_Request("Bearer not-a-token")) is None


def test_authn_exposes_only_subject_and_email():
    """No role or tenant field exists on the verified claims to be trusted."""
    assert set(TokenClaims.__dataclass_fields__) == {"subject", "email"}
    assert authn.principal_for is principal_for
