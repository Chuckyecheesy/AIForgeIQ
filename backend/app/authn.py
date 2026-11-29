"""Supabase Auth → Principal (V1.1b).

The identity provider answers exactly one question: *who is this?* It never
answers *what may they do*. A verified token yields a subject; the subject is
looked up in ``memberships``, and that row supplies the tenant and the role
(AT-017, D-068). Nothing in the token can widen either.

Why the token is verified locally: the project's public keys come from its JWKS
endpoint, so a request costs one signature check and one indexed row read, not a
network call to the provider. Keys are cached per process and matched by ``kid``.

What is deliberately ignored: the token's own ``role`` claim is Supabase's
(``"authenticated"``), not ours. Treating it as an application role would let a
provider-side value decide authorization; ``TokenClaims`` has no role field at
all, so this module cannot make that mistake.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Membership
from backend.app.tenancy import ROLES, Principal


class TokenError(Exception):
    """A token that cannot be trusted: malformed, expired, forged or foreign."""


@dataclass(frozen=True)
class TokenClaims:
    """The verified minimum. No role, no tenant, no permissions."""

    subject: str
    email: str | None = None


def bearer_token(request: Request) -> str | None:
    """The bearer token, or None when the request carries no usable credential."""
    header = request.headers.get("authorization") or ""
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    token = token.strip()
    return token or None


class SupabaseTokenVerifier:
    """Verify a Supabase access token against the project's published JWKS.

    ``jwks_client`` is injectable so tests can verify locally signed tokens
    without a network call; production builds a cached ``PyJWKClient``.
    """

    def __init__(
        self,
        project_url: str,
        audience: str = "authenticated",
        jwks_client=None,
    ):
        self.project_url = (project_url or "").rstrip("/")
        self.audience = audience
        self._jwks = jwks_client

    @property
    def issuer(self) -> str:
        return f"{self.project_url}/auth/v1"

    def jwks_client(self):
        if self._jwks is None:
            from jwt import PyJWKClient

            self._jwks = PyJWKClient(
                f"{self.issuer}/.well-known/jwks.json",
                cache_keys=True,
                lifespan=600,
            )
        return self._jwks

    def __call__(self, token: str) -> TokenClaims:
        import jwt

        try:
            signing_key = self.jwks_client().get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                signing_key.key,
                # Only the asymmetric algorithms Supabase issues. HS256 is
                # absent on purpose: a symmetric secret would be a second
                # long-lived credential to rotate and leak.
                algorithms=["ES256", "RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "sub"]},
            )
        except TokenError:
            raise
        except Exception as exc:  # jwt.* and transport failures alike
            raise TokenError(str(exc)) from exc
        subject = claims.get("sub")
        if not subject:
            raise TokenError("token has no subject")
        email = claims.get("email")
        return TokenClaims(subject=str(subject), email=str(email) if email else None)


def principal_for(session: Session, claims: TokenClaims) -> Principal | None:
    """Map a verified subject to a tenant and role; unknown subjects get None.

    A user with no membership row is not a member of any manufacturer, so the
    request is unauthenticated rather than quietly tenant-less. An unknown role
    value is refused for the same reason: a row we cannot interpret must not
    become an admin.
    """
    row = session.scalars(
        select(Membership).where(Membership.user_subject == claims.subject)
    ).first()
    if row is None or row.role not in ROLES:
        return None
    return Principal(
        tenant_id=int(row.manufacturer_id),
        role=row.role,
        name=claims.email or claims.subject,
        source="session",
    )


def build_resolver(
    session_factory: Callable[[], Session],
    verify: Callable[[str], TokenClaims],
) -> Callable[[Request], Principal | None]:
    """The ``app.state.principal_resolver`` V1.1a expects.

    Returns None for every refusal — no header, bad token, no membership — and
    ``get_principal`` turns that into 401. The resolver never raises into the
    route layer and never falls back to the demo tenant when a provider is
    configured.
    """

    def resolve(request: Request) -> Principal | None:
        token = bearer_token(request)
        if token is None:
            return None
        try:
            claims = verify(token)
        except TokenError:
            return None
        session = session_factory()
        try:
            return principal_for(session, claims)
        finally:
            session.close()

    return resolve
