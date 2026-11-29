"""Server-side principal and tenant scoping (V1.1a, AT-017).

The tenant is a property of the caller, never of the request: a route resolves a
:class:`Principal` from application state, then every lookup is scoped by it. A
cross-tenant id answers **404**, not 403, so the API never confirms that another
manufacturer's row exists.

V1.1a has no identity provider yet (that is the owner's V1.0 decision), so the
default ``TENANCY_MODE=demo`` resolves the single seeded tenant and leaves V0's
behaviour unchanged: a principal whose ``source`` is ``"demo"`` is unscoped. The
seam is the part that matters — ``request.app.state.principal_resolver`` is what
a provider-backed session plugs into in V1.1b, and it is what the isolation tests
install to act as a second tenant. ``TENANCY_MODE=enforced`` refuses any request
that arrives without a resolved principal.

Roles are checked here, on the server, per mutating route: hiding a control in the
UI is not a control (``manufacturer-admin`` may publish; ``reviewer`` may decide
claims; ``read-only`` may only read).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import (
    Claim,
    ClaimConflict,
    Document,
    DocumentVersion,
    Evidence,
    Manufacturer,
    Product,
)

MANUFACTURER_ADMIN = "manufacturer-admin"
REVIEWER = "reviewer"
READ_ONLY = "read-only"
ROLES = (MANUFACTURER_ADMIN, REVIEWER, READ_ONLY)
WRITE_ROLES = (MANUFACTURER_ADMIN, REVIEWER)
ADMIN_ROLES = (MANUFACTURER_ADMIN,)

DEMO = "demo"


@dataclass(frozen=True)
class Principal:
    """Who is calling, as the server resolved them — never as the client claims."""

    tenant_id: int | None
    role: str = MANUFACTURER_ADMIN
    name: str = "operator"
    source: str = DEMO

    @property
    def scoped(self) -> bool:
        """Whether queries must be filtered to this principal's tenant."""
        return self.source != DEMO and self.tenant_id is not None


def _error(status_code: int, detail: str):
    # Imported lazily: the route layer already turns ReviewError into a response.
    from backend.app.review import ReviewError

    return ReviewError(status_code, detail)


def demo_principal(session: Session) -> Principal:
    """The single seeded tenant, used until a provider resolves identity."""
    manufacturer = session.scalars(select(Manufacturer).order_by(Manufacturer.id)).first()
    return Principal(
        tenant_id=int(manufacturer.id) if manufacturer is not None else None,
        role=MANUFACTURER_ADMIN,
        name="operator",
        source=DEMO,
    )


def get_principal(request: Request, session: Session) -> Principal:
    """Resolve the caller from server-side state only.

    There is no header, query parameter or body field in this path: a principal
    that does not come from the resolver or the demo tenant cannot exist.
    """
    resolver: Callable[[Request], Principal | None] | None = getattr(
        request.app.state, "principal_resolver", None
    )
    if resolver is not None:
        principal = resolver(request)
        if principal is None:
            raise _error(401, "authentication required")
        return principal
    if request.app.state.settings.tenancy_mode == "enforced":
        raise _error(401, "authentication required")
    return demo_principal(session)


# -- roles ---------------------------------------------------------------
def require_role(principal: Principal, *roles: str) -> Principal:
    if principal.role not in roles:
        raise _error(
            403, f"role {principal.role!r} may not perform this action"
        )
    return principal


def require_write(principal: Principal) -> Principal:
    return require_role(principal, *WRITE_ROLES)


def require_admin(principal: Principal) -> Principal:
    return require_role(principal, *ADMIN_ROLES)


# -- ownership -----------------------------------------------------------
def owns_product(principal: Principal, product: Product | None) -> bool:
    if product is None:
        return False
    if not principal.scoped:
        return True
    return int(product.manufacturer_id) == int(principal.tenant_id)


def product_ids_for(principal: Principal):
    """Subquery of the product ids this principal may touch."""
    statement = select(Product.id)
    if principal.scoped:
        statement = statement.where(Product.manufacturer_id == int(principal.tenant_id))
    return statement


def owned_product(session: Session, principal: Principal, product_id) -> Product:
    product = session.get(Product, int(product_id))
    if not owns_product(principal, product):
        raise _error(404, "product not found")
    return product


def owned_claim(session: Session, principal: Principal, claim_id) -> Claim:
    claim = session.get(Claim, int(claim_id))
    if claim is None or claim.product_id is None:
        raise _error(404, "claim not found")
    if principal.scoped:
        owned_product(session, principal, claim.product_id)
    return claim


def owned_document(session: Session, principal: Principal, document_id) -> Document:
    document = session.get(Document, int(document_id))
    if document is None:
        raise _error(404, "document not found")
    if principal.scoped:
        if document.product_id is None:
            # Unowned documents cannot be attributed to a tenant yet; refusing is
            # the safe answer, not inheriting them.
            raise _error(404, "document not found")
        owned_product(session, principal, document.product_id)
    return document


def owned_evidence(session: Session, principal: Principal, evidence_id) -> Evidence:
    evidence = session.get(Evidence, int(evidence_id))
    if evidence is None:
        raise _error(404, "evidence unit not found")
    if principal.scoped:
        version = session.get(DocumentVersion, int(evidence.document_version_id))
        if version is None:
            raise _error(404, "evidence unit not found")
        owned_document(session, principal, version.document_id)
    return evidence


def owned_conflict(
    session: Session, principal: Principal, conflict_id
) -> ClaimConflict:
    conflict = session.get(ClaimConflict, int(conflict_id))
    if conflict is None or conflict.product_id is None:
        raise _error(404, "conflict not found")
    if principal.scoped:
        owned_product(session, principal, conflict.product_id)
    return conflict


# -- route-level combinations -------------------------------------------
def claim_for_write(session: Session, principal: Principal, claim_id) -> Claim:
    require_write(principal)
    return owned_claim(session, principal, claim_id)


def product_for_write(session: Session, principal: Principal, product_id) -> Product:
    require_write(principal)
    return owned_product(session, principal, product_id)


def product_for_publish(session: Session, principal: Principal, product_id) -> Product:
    require_admin(principal)
    return owned_product(session, principal, product_id)
