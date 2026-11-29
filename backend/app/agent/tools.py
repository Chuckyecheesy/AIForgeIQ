"""Read-only tools for the Change Impact Agent.

Exactly six tools, none of which can approve, publish or move a claim
(``specs/autonomous-change-impact-agent.md``; AT-016). Five read: documents,
versions, claims, evidence and claim comparisons. The sixth,
``generate_impact_report``, is the only write and it writes only
``change_events.impact_report`` after schema + ID validation. Applying the
report is ``backend.app.change_impact.apply_impact_report`` — deliberately not
part of this package.

Untrusted document text never enters a prompt here: every tool returns a
validated structured payload.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.report import validate_impact_report
from backend.app.models import (
    ChangeEvent,
    Claim,
    ClaimEvidence,
    Document,
    DocumentVersion,
    Evidence,
)
from backend.app.retrieval.indexing import BM25Index, VectorIndex
from backend.app.retrieval.pipeline import search as rag_search
from backend.app.retrieval.rerank import StandardReranker

TOOL_NAMES = frozenset(
    {
        "search_documents",
        "get_document_versions",
        "search_claims",
        "retrieve_evidence",
        "compare_claims",
        "generate_impact_report",
    }
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _claim_payload(
    claim: Claim, evidence_ids: list[int], dependencies: list[dict]
) -> dict:
    """A claim summary. Passages are never included — that is retrieve_evidence."""
    return {
        "id": claim.id,
        "product_id": claim.product_id,
        "field_key": claim.field_key,
        "value": claim.value,
        "unit": claim.unit,
        "evidence_scope": claim.evidence_scope,
        "status": claim.status,
        "origin": claim.origin,
        "source_document_version_id": claim.source_document_version_id,
        "evidence_ids": evidence_ids,
        "dependencies": dependencies,
        "created_at": _iso(claim.created_at),
    }


class ChangeImpactTools:
    """The agent's whole capability surface."""

    def __init__(
        self,
        session: Session,
        *,
        bm25_index: BM25Index | None = None,
        vector_index: VectorIndex | None = None,
        product_id: int | None = None,
    ) -> None:
        self.session = session
        self._bm25_index = bm25_index
        self._vector_index = vector_index
        # The event's product is this agent's whole world: every read below is
        # narrowed to it, so an investigation cannot pull another product's —
        # or another tenant's — claims, documents or passages into its report.
        self.product_id = int(product_id) if product_id is not None else None

    def _assert_product(self, product_id) -> None:
        if self.product_id is not None and int(product_id or 0) != self.product_id:
            raise ValueError("that record belongs to another product")

    def _evidence_statement(self):
        statement = select(Evidence)
        if self.product_id is not None:
            statement = (
                statement.join(
                    DocumentVersion, Evidence.document_version_id == DocumentVersion.id
                )
                .join(Document, DocumentVersion.document_id == Document.id)
                .where(Document.product_id == self.product_id)
            )
        return statement

    # -- index handles -----------------------------------------------------
    def _bm25(self) -> BM25Index:
        if self._bm25_index is None:
            index = BM25Index()
            index.add(
                [
                    {
                        "id": row.id,
                        "text": row.text or "",
                        "metadata": {"document_version_id": row.document_version_id},
                    }
                    for row in self.session.scalars(self._evidence_statement()).all()
                ]
            )
            self._bm25_index = index
        return self._bm25_index

    def _vector(self) -> VectorIndex:
        if self._vector_index is None:
            from backend.app.config import Settings
            from backend.app.retrieval.indexing import build_vector_index

            settings = Settings(_env_file=None)
            self._vector_index = build_vector_index(
                settings.vector_index, settings.chroma_persist_dir
            )
        return self._vector_index

    # -- read-only tools ---------------------------------------------------
    def search_documents(self, query: str, filters: dict | None = None) -> list[dict]:
        """Standard RAG retrieval: BM25 + vector → RRF → standard rerank."""
        filters = dict(filters or {})
        if self.product_id is not None:
            # The agent cannot widen its scope through a tool_input filter.
            filters["product_id"] = self.product_id
        tenant_id = None
        if self.product_id is not None:
            from backend.app.models import Product

            owner = self.session.scalar(
                select(Product.manufacturer_id).where(Product.id == self.product_id)
            )
            tenant_id = int(owner) if owner is not None else None
        results = rag_search(
            query,
            bm25_index=self._bm25(),
            vector_index=self._vector(),
            db=self.session,
            product_id=filters.get("product_id"),
            doc_type=filters.get("doc_type"),
            top_k=int(filters.get("top_k", 10)),
            reranker=StandardReranker(),
            tenant_id=tenant_id,
        )
        if not results:
            return []

        evidence_ids = [int(result["evidence_id"]) for result in results]
        rows = self.session.execute(
            select(Evidence, DocumentVersion, Document)
            .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id)
            .where(Evidence.id.in_(evidence_ids))
        ).all()
        by_id = {int(evidence.id): (evidence, version, document) for evidence, version, document in rows}

        units = []
        for result in results:
            entry = by_id.get(int(result["evidence_id"]))
            if entry is None:
                continue
            evidence, version, document = entry
            units.append(
                {
                    "evidence_id": int(evidence.id),
                    "document_id": int(version.document_id),
                    "document_version_id": int(evidence.document_version_id),
                    "version_no": int(version.version_no),
                    "title": document.title,
                    "doc_type": document.doc_type,
                    "locator_type": evidence.locator_type,
                    "locator": evidence.locator or {},
                    "preview": result.get("preview") or "",
                    "text": result.get("text") or "",
                    "score": result.get("score"),
                }
            )
        return units

    def get_document_versions(self, document_id: int) -> list[dict]:
        document = self.session.get(Document, int(document_id))
        if document is None:
            raise ValueError(f"document {document_id} not found")
        self._assert_product(document.product_id)
        versions = self.session.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document.id)
            .order_by(DocumentVersion.version_no)
        ).all()
        return [
            {
                "version_id": version.id,
                "document_id": version.document_id,
                "version_no": version.version_no,
                "sha256": version.sha256,
                "storage_key": version.storage_key,
                "mime_type": version.mime_type,
                "page_count": version.page_count,
                "uploaded_at": _iso(version.uploaded_at),
                "ingest_status": version.ingest_status,
            }
            for version in versions
        ]

    def search_claims(
        self,
        field_key: str | None = None,
        status: str | None = None,
        product_id: int | None = None,
    ) -> list[dict]:
        if self.product_id is not None:
            if product_id is not None:
                self._assert_product(product_id)
            product_id = self.product_id
        statement = select(Claim)
        if product_id is not None:
            statement = statement.where(Claim.product_id == int(product_id))
        if field_key:
            statement = statement.where(Claim.field_key == field_key)
        if status:
            statement = statement.where(Claim.status == status)
        found = self.session.scalars(statement.order_by(Claim.id)).all()

        links = self.session.execute(
            select(ClaimEvidence.claim_id, ClaimEvidence.evidence_id).order_by(
                ClaimEvidence.id
            )
        ).all()
        evidence_by_claim: dict[int, list[int]] = {}
        for claim_id, evidence_id in links:
            evidence_by_claim.setdefault(int(claim_id), []).append(int(evidence_id))

        # Dependencies: the competing claims on the same field, so the agent can
        # see what else a decision would touch without loading passages.
        by_field: dict[tuple, list[Claim]] = {}
        for claim in found:
            by_field.setdefault((claim.product_id, claim.field_key), []).append(claim)

        payloads = []
        for claim in found:
            rivals = [
                other
                for other in by_field[(claim.product_id, claim.field_key)]
                if other.id != claim.id
            ]
            dependencies = [
                {
                    "claim_id": rival.id,
                    "status": rival.status,
                    "value": rival.value,
                    "source_document_version_id": rival.source_document_version_id,
                }
                for rival in rivals
            ]
            payloads.append(
                _claim_payload(
                    claim, evidence_by_claim.get(int(claim.id), []), dependencies
                )
            )
        return payloads

    def retrieve_evidence(self, evidence_ids) -> list[dict]:
        """The only tool that returns passages — verbatim, with provenance."""
        units = []
        for evidence_id in evidence_ids or []:
            evidence = self.session.get(Evidence, int(evidence_id))
            if evidence is None:
                raise ValueError(f"evidence unit {evidence_id} not found")
            version = self.session.get(DocumentVersion, evidence.document_version_id)
            document = (
                self.session.get(Document, version.document_id) if version else None
            )
            if document is None:
                if self.product_id is not None:
                    raise ValueError(f"evidence unit {evidence_id} not found")
            else:
                self._assert_product(document.product_id)
            units.append(
                {
                    "evidence_id": evidence.id,
                    "document_version_id": evidence.document_version_id,
                    "document_id": version.document_id if version else None,
                    "title": document.title if document else None,
                    "locator_type": evidence.locator_type,
                    "locator": evidence.locator or {},
                    "verbatim_text": evidence.text or "",
                    "text_en": evidence.text_en,
                    "unit_hash": evidence.unit_hash,
                }
            )
        return units

    def compare_claims(self, claim_id_a: int, claim_id_b: int) -> dict:
        from backend.app.agent.report import canonical_value

        claim_a = self.session.get(Claim, int(claim_id_a))
        claim_b = self.session.get(Claim, int(claim_id_b))
        if claim_a is None:
            raise ValueError(f"claim {claim_id_a} not found")
        if claim_b is None:
            raise ValueError(f"claim {claim_id_b} not found")
        self._assert_product(claim_a.product_id)
        self._assert_product(claim_b.product_id)

        value_changed = canonical_value(claim_a.value) != canonical_value(claim_b.value)
        scope_changed = (claim_a.evidence_scope or "") != (claim_b.evidence_scope or "")
        return {
            "claim_id_a": claim_a.id,
            "claim_id_b": claim_b.id,
            "field_key": claim_a.field_key,
            "field_key_b": claim_b.field_key,
            "value_a": claim_a.value,
            "value_b": claim_b.value,
            "scope_a": claim_a.evidence_scope,
            "scope_b": claim_b.evidence_scope,
            "version_a": claim_a.source_document_version_id,
            "version_b": claim_b.source_document_version_id,
            "value_changed": value_changed,
            "scope_changed": scope_changed,
            "verdict": "changed" if (value_changed or scope_changed) else "unchanged",
        }

    # -- the only write ----------------------------------------------------
    def generate_impact_report(self, report) -> int:
        """Validate and persist the report; writes only ``change_events``."""
        payload = validate_impact_report(self.session, report)
        event = self.session.get(ChangeEvent, int(payload["change_event_id"]))
        if event is None:
            raise ValueError(
                f"change event {payload['change_event_id']} not found"
            )
        document = self.session.get(Document, event.document_id)
        if document is None:
            if self.product_id is not None:
                raise ValueError(f"change event {event.id} not found")
        else:
            self._assert_product(document.product_id)
        event.impact_report = payload
        self.session.commit()
        return int(event.id)
