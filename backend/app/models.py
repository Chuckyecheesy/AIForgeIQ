from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Manufacturer(Base):
    __tablename__ = "manufacturers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    legal_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    manufacturer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("manufacturers.id"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Membership(Base):
    """An authenticated user's tenant and role (V1.1b, D-068).

    ``user_subject`` is the provider's ``sub`` claim — an opaque identifier, not
    an email, because emails change. Roles live here rather than in the token so
    a provider-side group is never an authorization decision (AT-017).

    ``users`` above is the unused V0 placeholder; this table is the V1 source of
    truth until a later revision retires it.
    """

    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("user_subject", name="uq_memberships_user_subject"),
        CheckConstraint(
            "role in ('manufacturer-admin', 'reviewer', 'read-only')",
            name="ck_memberships_role",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_subject: Mapped[str] = mapped_column(String(64), nullable=False)
    manufacturer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("manufacturers.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    manufacturer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("manufacturers.id"), nullable=False
    )
    part_number: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    customer_part_number: Mapped[str | None] = mapped_column(String, nullable=True)
    name: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    doc_type: Mapped[str | None] = mapped_column(String, nullable=True)
    counterparty: Mapped[str | None] = mapped_column(String, nullable=True)
    relevance: Mapped[str | None] = mapped_column(String, nullable=True)
    parked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    versions: Mapped[list[DocumentVersion]] = relationship(
        order_by="DocumentVersion.version_no", back_populates="document"
    )


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    # Uniqueness is per tenant, not global: two manufacturers may legitimately
    # hold identical bytes (the same supplier certificate, say), while one
    # manufacturer may not hold the same bytes twice (AT-017, D-075). The tenant
    # is denormalized onto the version because a unique constraint can only see
    # its own row — documents -> products -> manufacturers is two joins away.
    __table_args__ = (
        UniqueConstraint(
            "manufacturer_id", "sha256", name="uq_document_versions_tenant_sha256"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(Integer, ForeignKey("documents.id"), nullable=False)
    # Nullable: an unowned document (V0 demo noise) belongs to no tenant, so its
    # versions sit outside the constraint. A scoped upload always names a
    # product, and the upload path sets this from that product.
    manufacturer_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("manufacturers.id", name="fk_document_versions_manufacturer_id"),
        nullable=True,
    )
    version_no: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    storage_key: Mapped[str] = mapped_column(String, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    ingest_status: Mapped[str | None] = mapped_column(String, nullable=True)
    ingest_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    process_run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    # Provenance metadata for reconciliation (original upload name + the
    # document's own creation/received dates when the source states them).
    original_filename: Mapped[str | None] = mapped_column(String, nullable=True)
    doc_creation_date: Mapped[str | None] = mapped_column(String, nullable=True)
    doc_received_date: Mapped[str | None] = mapped_column(String, nullable=True)

    document: Mapped[Document] = relationship(back_populates="versions")


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_version_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document_versions.id"), nullable=False
    )
    locator_type: Mapped[str | None] = mapped_column(String, nullable=True)
    locator: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    char_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    text_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit_hash: Mapped[str | None] = mapped_column(String, nullable=True)


class Claim(Base):
    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    field_key: Mapped[str] = mapped_column(String, nullable=False)
    value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    unit: Mapped[str | None] = mapped_column(String, nullable=True)
    evidence_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    origin: Mapped[str | None] = mapped_column(String, nullable=True)
    edited_by_operator: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    extraction_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_document_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("document_versions.id"), nullable=True
    )
    # Extended evidence metadata (reconciliation + calculation inputs).
    currency: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ClaimEvidence(Base):
    __tablename__ = "claim_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[int] = mapped_column(Integer, ForeignKey("claims.id"), nullable=False)
    evidence_id: Mapped[int] = mapped_column(Integer, ForeignKey("evidence.id"), nullable=False)
    assessment: Mapped[str | None] = mapped_column(String, nullable=True)
    assessed_by: Mapped[str | None] = mapped_column(String, nullable=True)
    assessment_meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ClaimConflict(Base):
    __tablename__ = "claim_conflicts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    field_key: Mapped[str | None] = mapped_column(String, nullable=True)
    claim_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    detected_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class ChangeEvent(Base):
    __tablename__ = "change_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(Integer, ForeignKey("documents.id"), nullable=False)
    old_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("document_versions.id"), nullable=True
    )
    new_version_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("document_versions.id"), nullable=True
    )
    detected_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    kind: Mapped[str | None] = mapped_column(String, nullable=True, default="revision")
    field_key: Mapped[str | None] = mapped_column(String, nullable=True)
    recency: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Cyclic with agent_runs.change_event_id. ``use_alter`` defers this
    # constraint so the schema can be sorted for DDL/autogenerate (D-065); the
    # frozen Alembic revision still creates it inline, and no runtime DDL uses
    # metadata ordering.
    agent_run_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "agent_runs.id",
            name="fk_change_events_agent_run_id",
            use_alter=True,
        ),
        nullable=True,
    )
    impact_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    affected_claim_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolution: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PassportVersion(Base):
    __tablename__ = "passport_versions"
    __table_args__ = (UniqueConstraint("product_id", "version_no", name="uq_passport_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(Integer, ForeignKey("products.id"), nullable=False)
    public_id: Mapped[str] = mapped_column(String, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    published_by: Mapped[str | None] = mapped_column(String, nullable=True)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    change_event_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("change_events.id"), nullable=False
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    iterations_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace: Mapped[list | None] = mapped_column(JSON, nullable=True)
    llm_profile: Mapped[str | None] = mapped_column(String, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ClaimStatusHistory(Base):
    __tablename__ = "claim_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    claim_id: Mapped[int] = mapped_column(Integer, ForeignKey("claims.id"), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String, nullable=True)
    to_status: Mapped[str | None] = mapped_column(String, nullable=True)
    reason: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ResearchRun(Base):
    """One external web-research run (audit trail; never a claim).

    ``WebResearchService`` records every attempt — including the degraded and
    failed ones — so an operator can see what was asked, which provider
    answered and which documents the run acquired. Research output is evidence
    only: it never creates, approves or publishes a claim
    (``specs/web-research.md``).
    """

    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str | None] = mapped_column(String, nullable=True)
    profile: Mapped[str | None] = mapped_column(String, nullable=True)
    provider: Mapped[str | None] = mapped_column(String, nullable=True)
    # The backend the run asked for ("auto" or a pinned slug); ``provider`` is
    # who actually answered, so the two are recorded separately.
    requested_provider: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    result_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_documents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    document_version_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class Calculation(Base):
    """A deterministic, reproducible calculation result (insert-only).

    A recompute inserts a new row and stamps the superseded row ``superseded``;
    the passport reads only ``approved`` rows, so the latest calculation is never
    confused with the latest approved one (``specs/database-schema.md``).
    """

    __tablename__ = "calculations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    formula_key: Mapped[str] = mapped_column(String, nullable=False)
    formula_version: Mapped[str] = mapped_column(String, nullable=False)
    input_claim_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    output_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output_unit: Mapped[str | None] = mapped_column(String, nullable=True)
    currency: Mapped[str | None] = mapped_column(String, nullable=True)
    conversion_rate: Mapped[float | None] = mapped_column(nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    supersedes_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("calculations.id"), nullable=True
    )


class CalculationInput(Base):
    """One input to a calculation, snapshotted from its source claim (insert-only)."""

    __tablename__ = "calculation_inputs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    calculation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("calculations.id"), nullable=False
    )
    claim_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("claims.id"), nullable=True
    )
    input_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    unit: Mapped[str | None] = mapped_column(String, nullable=True)
    currency: Mapped[str | None] = mapped_column(String, nullable=True)
    conversion_rate: Mapped[float | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ReconciliationAssessment(Base):
    """A new-claim-vs-existing comparison and its classification (insert-only)."""

    __tablename__ = "reconciliation_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    field_key: Mapped[str | None] = mapped_column(String, nullable=True)
    new_claim_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("claims.id"), nullable=True
    )
    existing_claim_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    classification: Mapped[str | None] = mapped_column(String, nullable=True)
    ai_explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    resolved_approval_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("approval_records.id"), nullable=True
    )


class ApprovalRecord(Base):
    """An append-only human decision over a claim / calculation / assessment."""

    __tablename__ = "approval_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("products.id"), nullable=True
    )
    activity: Mapped[str | None] = mapped_column(String, nullable=True)
    actor: Mapped[str | None] = mapped_column(String, nullable=True)
    human_name: Mapped[str | None] = mapped_column(String, nullable=True)
    decision: Mapped[str | None] = mapped_column(String, nullable=True)
    previous_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    proposed_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    final_value: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    calculation_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    claim_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("claims.id"), nullable=True
    )
    # Cyclic with reconciliation_assessments.resolved_approval_id; deferred for
    # the same reason as change_events.agent_run_id (D-065).
    reconciliation_assessment_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "reconciliation_assessments.id",
            name="fk_approval_records_reconciliation_assessment_id",
            use_alter=True,
        ),
        nullable=True,
    )
    at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )


class ProcessingJob(Base):
    """A durable unit of background work (V1.2).

    The row replaces the in-request thread: it carries the idempotency key that
    keeps a repeated request from starting a second run, the attempt counter
    that bounds retries, and the lease a worker holds while executing. A worker
    that dies leaves an expired lease to be reclaimed instead of a version
    stuck mid-pipeline.
    """

    __tablename__ = "processing_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    target_id: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    state: Mapped[str] = mapped_column(
        String, nullable=False, index=True, server_default=text("'queued'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("3")
    )
    lease_owner: Mapped[str | None] = mapped_column(String, nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
