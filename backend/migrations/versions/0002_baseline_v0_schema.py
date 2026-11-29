"""baseline V0 schema

The frozen baseline of the schema V0 shipped: the 18 tables that predate Alembic,
written out as literal DDL so this revision keeps building the V0 shape after the
models move on. ``0001_processing_jobs`` already added the nineteenth, so from an
empty database the two revisions together build the whole schema and
``alembic check`` on the result reports no pending operations.

Every create is guarded: a database that predates Alembic
(``data/demo-snapshot.sqlite``, any local ``data/db.sqlite``) already carries
these tables, and applying the baseline to it must record history without
rebuilding anything or touching a row.

The foreign-key cycle between ``agent_runs``, ``change_events`` and
``reconciliation_assessments`` is V0's existing shape and is harmless on SQLite,
which does not enforce it at create time; it must be broken before the schema
moves to Postgres (see ``specs/database-schema.md``).

Revision ID: 0002_baseline_v0_schema
Revises: 0001_processing_jobs
Create Date: 2026-11-29

"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_baseline_v0_schema"
down_revision = "0001_processing_jobs"
branch_labels = None
depends_on = None

METADATA = sa.MetaData()

TABLES = [
    sa.Table(
        "agent_runs",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("change_event_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("iterations_used", sa.Integer()),
        sa.Column("trace", sa.JSON()),
        sa.Column("llm_profile", sa.String()),
        sa.Column("outcome", sa.String()),
        sa.Column("error", sa.Text()),
        sa.PrimaryKeyConstraint("id"),
        # Deferred: change_events is created after this table, and Postgres
        # enforces the reference at create time (see DEFERRED_FOREIGN_KEYS).
    ),

    sa.Table(
        "approval_records",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("activity", sa.String()),
        sa.Column("actor", sa.String()),
        sa.Column("human_name", sa.String()),
        sa.Column("decision", sa.String()),
        sa.Column("previous_value", sa.JSON()),
        sa.Column("proposed_value", sa.JSON()),
        sa.Column("final_value", sa.JSON()),
        sa.Column("reason", sa.Text()),
        sa.Column("evidence_ids", sa.JSON()),
        sa.Column("calculation_ids", sa.JSON()),
        sa.Column("claim_id", sa.Integer()),
        sa.Column("reconciliation_assessment_id", sa.Integer()),
        sa.Column("at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        # Deferred for the same reason: reconciliation_assessments is created
        # later and references this table back (D-065 cycle).
    ),

    sa.Table(
        "change_events",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("old_version_id", sa.Integer()),
        sa.Column("new_version_id", sa.Integer()),
        sa.Column("detected_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("status", sa.String()),
        sa.Column("kind", sa.String()),
        sa.Column("field_key", sa.String()),
        sa.Column("recency", sa.JSON()),
        sa.Column("agent_run_id", sa.Integer()),
        sa.Column("impact_report", sa.JSON()),
        sa.Column("affected_claim_ids", sa.JSON()),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("resolution", sa.JSON()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["old_version_id"], ["document_versions.id"]),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["new_version_id"], ["document_versions.id"]),
    ),

    sa.Table(
        "manufacturers",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("name", sa.String(), nullable=False, unique=True),
        sa.Column("legal_address", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    ),

    sa.Table(
        "reconciliation_assessments",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("field_key", sa.String()),
        sa.Column("new_claim_id", sa.Integer()),
        sa.Column("existing_claim_ids", sa.JSON()),
        sa.Column("classification", sa.String()),
        sa.Column("ai_explanation", sa.Text()),
        sa.Column("evidence_ids", sa.JSON()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_approval_id", sa.Integer()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["resolved_approval_id"], ["approval_records.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["new_claim_id"], ["claims.id"]),
    ),

    sa.Table(
        "products",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("manufacturer_id", sa.Integer(), nullable=False),
        sa.Column("part_number", sa.String(), nullable=False, unique=True),
        sa.Column("customer_part_number", sa.String()),
        sa.Column("name", sa.Text()),
        sa.Column("public_id", sa.String()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["manufacturer_id"], ["manufacturers.id"]),
    ),

    sa.Table(
        "users",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("manufacturer_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String()),
        sa.Column("role", sa.String()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["manufacturer_id"], ["manufacturers.id"]),
    ),

    sa.Table(
        "calculations",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("formula_key", sa.String(), nullable=False),
        sa.Column("formula_version", sa.String(), nullable=False),
        sa.Column("input_claim_ids", sa.JSON()),
        sa.Column("output_value", sa.JSON()),
        sa.Column("output_unit", sa.String()),
        sa.Column("currency", sa.String()),
        sa.Column("conversion_rate", sa.Double()),
        sa.Column("status", sa.String()),
        sa.Column("approved_by", sa.String()),
        sa.Column("approved_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("supersedes_id", sa.Integer()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["supersedes_id"], ["calculations.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
    ),

    sa.Table(
        "claim_conflicts",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("field_key", sa.String()),
        sa.Column("claim_ids", sa.JSON()),
        sa.Column("detected_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("resolution", sa.JSON()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
    ),

    sa.Table(
        "documents",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("doc_type", sa.String()),
        sa.Column("counterparty", sa.String()),
        sa.Column("relevance", sa.String()),
        sa.Column("parked_reason", sa.Text()),
        sa.Column("language", sa.String()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
    ),

    sa.Table(
        "passport_versions",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON()),
        sa.Column("published_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("published_by", sa.String()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "version_no", name="uq_passport_version"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
    ),

    sa.Table(
        "research_runs",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("topic", sa.String()),
        sa.Column("profile", sa.String()),
        sa.Column("provider", sa.String()),
        sa.Column("requested_provider", sa.String()),
        sa.Column("status", sa.String()),
        sa.Column("result_count", sa.Integer()),
        sa.Column("created_documents", sa.Integer()),
        sa.Column("document_version_ids", sa.JSON()),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
    ),

    sa.Table(
        "document_versions",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("sha256", sa.String(), nullable=False, unique=True),
        sa.Column("storage_key", sa.String(), nullable=False),
        sa.Column("mime_type", sa.String()),
        sa.Column("page_count", sa.Integer()),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("ingest_status", sa.String()),
        sa.Column("ingest_error", sa.Text()),
        sa.Column("process_run_id", sa.String()),
        sa.Column("original_filename", sa.String()),
        sa.Column("doc_creation_date", sa.String()),
        sa.Column("doc_received_date", sa.String()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
    ),

    sa.Table(
        "claims",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("product_id", sa.Integer()),
        sa.Column("field_key", sa.String(), nullable=False),
        sa.Column("value", sa.JSON()),
        sa.Column("unit", sa.String()),
        sa.Column("evidence_scope", sa.String()),
        sa.Column("status", sa.String()),
        sa.Column("origin", sa.String()),
        sa.Column("edited_by_operator", sa.Boolean()),
        sa.Column("extraction_meta", sa.JSON()),
        sa.Column("source_document_version_id", sa.Integer()),
        sa.Column("currency", sa.String()),
        sa.Column("country", sa.String()),
        sa.Column("verification_status", sa.String()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["source_document_version_id"], ["document_versions.id"]),
    ),

    sa.Table(
        "evidence",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("document_version_id", sa.Integer(), nullable=False),
        sa.Column("locator_type", sa.String()),
        sa.Column("locator", sa.JSON()),
        sa.Column("char_start", sa.Integer()),
        sa.Column("char_end", sa.Integer()),
        sa.Column("text", sa.Text()),
        sa.Column("text_en", sa.Text()),
        sa.Column("unit_hash", sa.String()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["document_version_id"], ["document_versions.id"]),
    ),

    sa.Table(
        "calculation_inputs",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("calculation_id", sa.Integer(), nullable=False),
        sa.Column("claim_id", sa.Integer()),
        sa.Column("input_value", sa.JSON()),
        sa.Column("unit", sa.String()),
        sa.Column("currency", sa.String()),
        sa.Column("conversion_rate", sa.Double()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.ForeignKeyConstraint(["calculation_id"], ["calculations.id"]),
    ),

    sa.Table(
        "claim_evidence",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("evidence_id", sa.Integer(), nullable=False),
        sa.Column("assessment", sa.String()),
        sa.Column("assessed_by", sa.String()),
        sa.Column("assessment_meta", sa.JSON()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
        sa.ForeignKeyConstraint(["evidence_id"], ["evidence.id"]),
    ),

    sa.Table(
        "claim_status_history",
        METADATA,
        sa.Column("id", sa.Integer(), nullable=False, primary_key=True),
        sa.Column("claim_id", sa.Integer(), nullable=False),
        sa.Column("from_status", sa.String()),
        sa.Column("to_status", sa.String()),
        sa.Column("reason", sa.JSON()),
        sa.Column("at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["claim_id"], ["claims.id"]),
    ),

]


# Cycles the baseline creates in a forward-referencing order: the constraint
# points at a table that does not exist yet, so it is emitted after the loop.
# Names match the models where they are named (D-065).
DEFERRED_FOREIGN_KEYS = (
    (
        "fk_agent_runs_change_event_id",
        "agent_runs",
        "change_events",
        ["change_event_id"],
        ["id"],
    ),
    (
        "fk_approval_records_reconciliation_assessment_id",
        "approval_records",
        "reconciliation_assessments",
        ["reconciliation_assessment_id"],
        ["id"],
    ),
)


# SQLite cannot ALTER TABLE ADD CONSTRAINT, so the two cycle edges are attached
# inline — exactly the shape the V0 schema always had. Postgres defers them
# instead (DEFERRED_FOREIGN_KEYS) because it enforces references at create time.
SQLITE_INLINE_FOREIGN_KEYS = (
    ("agent_runs", "change_event_id", "change_events"),
    ("approval_records", "reconciliation_assessment_id", "reconciliation_assessments"),
)

_sqlite_cycles_attached = False


def _attach_sqlite_cycles() -> None:
    """Give SQLite's tables the two cycle constraints before they are created.

    Idempotent: the module metadata outlives a single migration when several
    upgrades run in one process (the suite), and a duplicate constraint would
    fail the second create.
    """
    global _sqlite_cycles_attached
    if _sqlite_cycles_attached:
        return
    for table_name, local_column, referred in SQLITE_INLINE_FOREIGN_KEYS:
        table = METADATA.tables[table_name]
        already = any(
            local_column in constraint.columns
            for constraint in table.constraints
            if isinstance(constraint, sa.ForeignKeyConstraint)
        )
        if not already:
            table.append_constraint(
                sa.ForeignKeyConstraint([local_column], [f"{referred}.id"])
            )
    _sqlite_cycles_attached = True


def upgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        # Dependency-sorted creation, because Postgres rejects a reference to a
        # table that does not exist yet. checkfirst keeps the pre-Alembic guard:
        # an existing table is recorded, not rebuilt over live rows.
        METADATA.create_all(bind, checkfirst=True)
        for name, table, referred, local_columns, remote_columns in DEFERRED_FOREIGN_KEYS:
            op.create_foreign_key(name, table, referred, local_columns, remote_columns)
        return

    # SQLite: the original V0 behaviour — inline foreign keys, list order, and
    # the same per-table guard. create_all would refuse to sort a metadata that
    # contains the cycles, which is why the order is explicit here.
    _attach_sqlite_cycles()
    existing = set(sa.inspect(bind).get_table_names())
    for table in TABLES:
        if table.name in existing:
            continue
        table.create(bind)


def downgrade() -> None:
    bind = op.get_bind()
    existing = set(sa.inspect(bind).get_table_names())
    for table in reversed(TABLES):
        if table.name in existing:
            op.drop_table(table.name)
