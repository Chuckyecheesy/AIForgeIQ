"""Standard RAG retrieval pipeline facade.

Hybrid retrieval: BM25 leg + vector leg → RRF fusion (k=60) → StandardReranker
→ reranked evidence units with provenance. Used by GET /api/search.

Product / doc_type scoping is applied to both legs: the vector leg filters via
Chroma metadata, and the BM25 leg is intersected with the set of evidence ids
that belong to the requested product (Document ↔ DocumentVersion ↔ Evidence).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentVersion, Evidence
from backend.app.retrieval.context import ContextSelector
from backend.app.retrieval.fusion import rrf_fuse
from backend.app.retrieval.indexing import BM25Index, VectorIndex
from backend.app.retrieval.rerank import StandardReranker

_PREVIEW_LEN = 220


def _normalize_query(query: str) -> str:
    return " ".join((query or "").split())


def _vector_where(product_id=None):
    if product_id is None:
        return None
    return {"product_id": int(product_id)}


def _allowed_evidence_ids(db: Session, product_id=None, doc_type=None) -> set[str] | None:
    """Return the evidence ids in scope, or None when the query is unscoped."""
    if product_id is None and not doc_type:
        return None
    stmt = (
        select(Evidence.id)
        .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
    )
    if product_id is not None:
        stmt = stmt.where(Document.product_id == int(product_id))
    if doc_type:
        stmt = stmt.where(Document.doc_type == doc_type)
    return {str(row) for row in db.scalars(stmt).all()}


def _fetch_units(db: Session, ids, product_id=None, doc_type=None):
    """Fetch evidence rows for the given ids, preserving the input order."""
    if not ids:
        return []
    rows = (
        db.execute(
            select(Evidence, DocumentVersion, Document)
            .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id)
            .where(Evidence.id.in_([int(i) for i in ids]))
        )
        .all()
    )
    by_id = {
        str(evidence.id): (evidence, version, document)
        for evidence, version, document in rows
    }
    units = []
    for uid in ids:
        entry = by_id.get(str(uid))
        if entry is None:
            continue
        evidence, version, document = entry
        if product_id is not None and document.product_id != int(product_id):
            continue
        if doc_type is not None and document.doc_type != doc_type:
            continue
        locator = evidence.locator if isinstance(evidence.locator, dict) else {}
        units.append(
            {
                "id": evidence.id,
                "document_version_id": evidence.document_version_id,
                "document_id": version.document_id,
                "version_no": version.version_no,
                "locator_type": evidence.locator_type,
                "locator": locator,
                "text": evidence.text or "",
                "embedding": None,
            }
        )
    return units


def search(
    query: str,
    *,
    bm25_index: BM25Index,
    vector_index: VectorIndex,
    db: Session,
    product_id=None,
    doc_type=None,
    top_k: int = 20,
    reranker: StandardReranker | None = None,
    token_budget: int | None = None,
    apply_context: bool = False,
    allowed_evidence_ids: set[str] | None = None,
    tenant_id: int | None = None,
) -> list[dict]:
    query = _normalize_query(query)
    if not query:
        return []

    candidate_limit = max(top_k * 3, 20)
    allowed = _allowed_evidence_ids(db, product_id, doc_type)
    # A tenant scope is a hard ceiling: product/doc_type can only narrow it. The
    # intersection is always a set, so a caller-supplied filter cannot widen it.
    if allowed_evidence_ids is not None:
        allowed = (
            set(allowed_evidence_ids)
            if allowed is None
            else allowed & set(allowed_evidence_ids)
        )
        if not allowed:
            return []

    # BM25 leg — rank the whole corpus, then scope to the product's evidence.
    bm25_ids = bm25_index.search(query, top_k=None)
    if allowed is not None:
        bm25_ids = [uid for uid in bm25_ids if uid in allowed]
    bm25_ids = bm25_ids[:candidate_limit]

    # Vector leg — the tenant's own collection (D-076), metadata filter for
    # product, doc_type via the allowed set.
    vector_leg = (
        vector_index.for_tenant(int(tenant_id))
        if tenant_id is not None
        else vector_index
    )
    vector_ids = vector_leg.search(
        query, top_k=candidate_limit, filters=_vector_where(product_id)
    )
    if allowed is not None:
        vector_ids = [uid for uid in vector_ids if uid in allowed]

    fused = rrf_fuse([bm25_ids, vector_ids], k=60)

    units = _fetch_units(db, fused, product_id=product_id, doc_type=doc_type)
    if not units:
        return []

    reranker = reranker or StandardReranker()
    reranked = reranker.rerank(query, units, query_embedding=None)

    if apply_context:
        reranked = ContextSelector(token_budget=token_budget).select(reranked)

    results = []
    for unit in reranked[:top_k]:
        text = unit.get("text", "")
        results.append(
            {
                "evidence_id": unit["id"],
                "locator": unit.get("locator") or {},
                "preview": text[:_PREVIEW_LEN],
                "document_id": unit["document_id"],
                "version_no": unit["version_no"],
                "locator_type": unit.get("locator_type"),
                "text": text,
                "score": unit.get("score"),
            }
        )
    return results
