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
    Calculation,
    ChangeEvent,
    Claim,
    ClaimConflict,
    Document,
    DocumentVersion,
    Evidence,
    Manufacturer,
    Product,
    ReconciliationAssessment,
)
from backend.app.retrieval.indexing import BM25Index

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


def actor_for(principal: Principal, requested: str | None = None) -> str | None:
    """Who is recorded on a decision: the resolved identity, not the request.

    Once a session resolved the caller, its name *is* the identity — the verified
    email, or the subject when the provider sent none. Anything the body says
    about the actor is ignored, because a reviewer whose name is on the audit row
    must be the reviewer who made the call, not whoever signed the JSON.

    The demo principal has no identity to record (V0 has no accounts), so the
    body's actor is returned unchanged and ``review.ensure_human_actor`` keeps
    its default and its agent refusal (AT-016).
    """
    if principal.source != DEMO:
        name = (principal.name or "").strip()
        if name:
            return name
    return requested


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


def require_owned_evidence(
    session: Session, principal: Principal, evidence_ids
) -> None:
    """Every cited evidence unit must be the caller's; a foreign id is 404.

    A write that cites evidence is a citation into a corpus, so accepting an id
    the caller cannot read would copy another tenant's passage into a claim (and
    from there into a review surface, a passport draft or a report).
    """
    for evidence_id in sorted({int(item) for item in (evidence_ids or [])}):
        owned_evidence(session, principal, evidence_id)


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


# -- retrieval and change events ----------------------------------------
def owned_change_event(
    session: Session, principal: Principal, change_event_id
) -> ChangeEvent:
    event = session.get(ChangeEvent, int(change_event_id))
    if event is None or event.document_id is None:
        raise _error(404, "change event not found")
    if principal.scoped:
        document = session.get(Document, int(event.document_id))
        if document is None or document.product_id is None:
            raise _error(404, "change event not found")
        owned_product(session, principal, document.product_id)
    return event


def owned_calculation(
    session: Session, principal: Principal, calculation_id
) -> Calculation:
    row = session.get(Calculation, int(calculation_id))
    if row is None:
        raise _error(404, "calculation not found")
    if principal.scoped:
        if row.product_id is None:
            raise _error(404, "calculation not found")
        owned_product(session, principal, row.product_id)
    return row


def owned_assessment(
    session: Session, principal: Principal, assessment_id
) -> ReconciliationAssessment:
    row = session.get(ReconciliationAssessment, int(assessment_id))
    if row is None:
        raise _error(404, "reconciliation assessment not found")
    if principal.scoped:
        if row.product_id is None:
            raise _error(404, "reconciliation assessment not found")
        owned_product(session, principal, row.product_id)
    return row


def evidence_ids_for(session: Session, principal: Principal) -> set[str] | None:
    """Every evidence id this principal may retrieve, or None when unscoped.

    This is the authoritative retrieval scope: it is intersected with whatever
    the product/doc_type filter allows, so a request can only ever narrow it.
    """
    if not principal.scoped:
        return None
    statement = (
        select(Evidence.id)
        .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .where(Document.product_id.in_(product_ids_for(principal)))
    )
    return {str(row) for row in session.scalars(statement).all()}


def _index_units(session: Session, tenant_id: int) -> list[dict]:
    rows = session.execute(
        select(
            Evidence.id,
            Evidence.text,
            Evidence.document_version_id,
        )
        .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .join(Product, Document.product_id == Product.id)
        .where(Product.manufacturer_id == int(tenant_id))
    ).all()
    return [
        {
            "id": evidence_id,
            "text": text or "",
            "metadata": {"document_version_id": version_id},
        }
        for evidence_id, text, version_id in rows
    ]


def units_by_tenant(session: Session) -> dict[int, list[dict]]:
    """Every evidence unit that belongs to a tenant, grouped by manufacturer."""
    rows = session.execute(
        select(
            Product.manufacturer_id,
            Evidence.id,
            Evidence.text,
            Evidence.document_version_id,
        )
        .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .join(Product, Document.product_id == Product.id)
        .where(Product.manufacturer_id.isnot(None))
    ).all()
    grouped: dict[int, list[dict]] = {}
    for manufacturer_id, evidence_id, text, version_id in rows:
        grouped.setdefault(int(manufacturer_id), []).append(
            {
                "id": evidence_id,
                "text": text or "",
                "metadata": {"document_version_id": version_id},
            }
        )
    return grouped


def rebuild_tenant_indexes(
    session: Session, units: dict[int, list[dict]] | None = None
) -> dict[int, BM25Index]:
    """One BM25 index per manufacturer, built at startup.

    A shared index would rank another tenant's passages against this tenant's
    query before the results are filtered — slow leakage of *ranking*, and a
    recall hole when a foreign corpus dominates the candidate list. The vector
    leg is separated physically instead: one Chroma collection per tenant
    (D-077).
    """
    indexes: dict[int, BM25Index] = {}
    for tenant_id, tenant_units in (units or units_by_tenant(session)).items():
        index = BM25Index()
        index.add(tenant_units)
        indexes[tenant_id] = index
    return indexes


def prime_tenant_vectors(vector_index, units: dict[int, list[dict]]) -> None:
    """Fill a cold tenant vector collection from the database at startup.

    The vector store is a derived index, so a fresh process must not serve a
    scoped query against an empty collection. ``add`` is an upsert and the count
    check keeps a warm collection from being re-embedded on every start.
    """
    for tenant_id, tenant_units in units.items():
        view = vector_index.for_tenant(int(tenant_id))
        if view.count() < len(tenant_units):
            view.add(tenant_units)


def tenant_index_for_units(
    app, tenant_id: int, units: list[dict] | None
) -> BM25Index:
    """Add units to one tenant's index, creating it first.

    The caller holds ``app.state.retrieval_lock``; taking it here would deadlock
    the ingestion path, which already holds it while indexing a version.
    """
    indexes = getattr(app.state, "bm25_by_tenant", None)
    if indexes is None:
        indexes = {}
        app.state.bm25_by_tenant = indexes
    index = indexes.get(int(tenant_id))
    if index is None:
        index = BM25Index()
        indexes[int(tenant_id)] = index
    if units:
        index.add(units)
    return index


def bm25_for(app, principal: Principal, session: Session) -> BM25Index:
    """The index a scoped caller's query runs against (lazily built)."""
    if not principal.scoped:
        return app.state.bm25_index
    indexes = app.state.bm25_by_tenant
    tenant_id = int(principal.tenant_id)
    index = indexes.get(tenant_id)
    if index is not None:
        return index
    units = _index_units(session, tenant_id)
    lock = getattr(app.state, "retrieval_lock", None)
    if lock is None:
        return tenant_index_for_units(app, tenant_id, units)
    with lock:
        index = indexes.get(tenant_id)
        if index is None:
            index = tenant_index_for_units(app, tenant_id, units)
    return index
