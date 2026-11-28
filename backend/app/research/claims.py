"""Turn an acquired research source into a draft claim.

The operator reads a regulation page and cites the passage they are relying on.
This service does exactly that and nothing more: it resolves the evidence unit,
refuses anything that is not external research, and hands off to the existing
deterministic ``review.manual_entry`` path, so the claim lands as
``needs_review`` with the evidence linked and approval still human-only
(``specs/web-research.md``, ``docs/decisions-log.md`` D-029).

It never invents a value: the operator supplies the value they read; the source
supplies the provenance.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentVersion, Evidence, Product
from backend.app.research.service import WEB_DOC_TYPE
from backend.app.review import ReviewError, manual_entry


def research_source_for(session: Session, evidence_id: int) -> tuple[Evidence, Document]:
    """Load an evidence unit and its document, or explain why it is not a source."""
    evidence = session.get(Evidence, evidence_id)
    if evidence is None:
        raise ReviewError(404, "evidence unit not found")
    version = session.get(DocumentVersion, evidence.document_version_id)
    document = session.get(Document, version.document_id) if version is not None else None
    if document is None or document.doc_type != WEB_DOC_TYPE:
        raise ReviewError(
            409,
            "evidence is not an external research source; enter the claim against "
            "the document it came from",
        )
    if (evidence.locator_type or "") != "web":
        raise ReviewError(409, "evidence is not a web research unit")
    return evidence, document


def create_claim_from_source(
    session: Session,
    evidence_id: int,
    *,
    field_key: str,
    value,
    unit: str | None = None,
    evidence_scope: str = "unknown",
    product_id: int | None = None,
    actor: str | None = None,
):
    """Create a ``needs_review`` claim citing this research evidence unit."""
    evidence, document = research_source_for(session, evidence_id)

    resolved_product_id = product_id if product_id is not None else document.product_id
    if resolved_product_id is None:
        raise ReviewError(
            422, "product_id is required: this source is not scoped to a product"
        )
    product = session.get(Product, resolved_product_id)
    if product is None:
        raise ReviewError(404, "product not found")

    claim = manual_entry(
        session,
        product=product,
        field_key=field_key,
        value=value,
        evidence_scope=evidence_scope,
        evidence_id=evidence.id,
        actor=actor,
    )

    # Provenance-flavoured metadata only: the value and its citation are already
    # recorded by manual_entry; this labels where the citation came from so the
    # review queue and the publish gate can tell external context from internal
    # evidence.
    locator = evidence.locator if isinstance(evidence.locator, dict) else {}
    meta = dict(claim.extraction_meta or {})
    meta.update(
        {
            "source_class": "external_research",
            "source_url": locator.get("url"),
            "source_host": locator.get("host"),
            "source_retrieved_at": locator.get("retrieved_at"),
            "source_sha256": locator.get("content_sha256"),
        }
    )
    claim.extraction_meta = meta
    if unit:
        claim.unit = unit
    session.commit()
    return claim


__all__ = ["create_claim_from_source", "research_source_for"]
