import os

import pytest
import sqlalchemy.exc

EXPECTED_TABLES = {
    "manufacturers",
    "users",
    "memberships",
    "products",
    "documents",
    "document_versions",
    "evidence",
    "claims",
    "claim_evidence",
    "claim_conflicts",
    "change_events",
    "passport_versions",
    "agent_runs",
    "claim_status_history",
    "calculations",
    "calculation_inputs",
    "reconciliation_assessments",
    "approval_records",
    "research_runs",
    "processing_jobs",
}

EXPECTED_COLUMNS = {
    "memberships": {
        "id",
        "user_subject",
        "manufacturer_id",
        "role",
        "email",
        "created_at",
    },
    "research_runs": {
        "id",
        "product_id",
        "query",
        "topic",
        "profile",
        "provider",
        "requested_provider",
        "status",
        "result_count",
        "created_documents",
        "document_version_ids",
        "error",
        "created_at",
    },
    "manufacturers": {"id", "name", "legal_address", "created_at"},
    "users": {"id", "manufacturer_id", "name", "role", "created_at"},
    "products": {
        "id",
        "manufacturer_id",
        "part_number",
        "customer_part_number",
        "name",
        "public_id",
        "created_at",
    },
    "documents": {
        "id",
        "product_id",
        "title",
        "doc_type",
        "counterparty",
        "relevance",
        "parked_reason",
        "language",
        "created_at",
    },
    "document_versions": {
        "id",
        "document_id",
        "manufacturer_id",
        "version_no",
        "sha256",
        "storage_key",
        "mime_type",
        "page_count",
        "uploaded_at",
        "ingest_status",
        "ingest_error",
        "process_run_id",
        "original_filename",
        "doc_creation_date",
        "doc_received_date",
    },
    "evidence": {
        "id",
        "document_version_id",
        "locator_type",
        "locator",
        "char_start",
        "char_end",
        "text",
        "text_en",
        "unit_hash",
    },
    "claims": {
        "id",
        "product_id",
        "field_key",
        "value",
        "unit",
        "evidence_scope",
        "status",
        "origin",
        "edited_by_operator",
        "extraction_meta",
        "source_document_version_id",
        "currency",
        "country",
        "verification_status",
        "created_at",
        "updated_at",
    },
    "claim_evidence": {
        "id",
        "claim_id",
        "evidence_id",
        "assessment",
        "assessed_by",
        "assessment_meta",
        "created_at",
    },
    "claim_conflicts": {
        "id",
        "product_id",
        "field_key",
        "claim_ids",
        "detected_at",
        "resolved_at",
        "resolution",
    },
    "change_events": {
        "id",
        "document_id",
        "old_version_id",
        "new_version_id",
        "detected_at",
        "status",
        "kind",
        "field_key",
        "recency",
        "agent_run_id",
        "impact_report",
        "affected_claim_ids",
        "resolved_at",
        "resolution",
    },
    "passport_versions": {
        "id",
        "product_id",
        "public_id",
        "version_no",
        "payload",
        "published_at",
        "published_by",
    },
    "agent_runs": {
        "id",
        "change_event_id",
        "created_at",
        "finished_at",
        "iterations_used",
        "trace",
        "llm_profile",
        "outcome",
        "error",
    },
    "claim_status_history": {"id", "claim_id", "from_status", "to_status", "reason", "at"},
    "calculations": {
        "id",
        "product_id",
        "formula_key",
        "formula_version",
        "input_claim_ids",
        "output_value",
        "output_unit",
        "currency",
        "conversion_rate",
        "status",
        "approved_by",
        "approved_at",
        "created_at",
        "supersedes_id",
    },
    "calculation_inputs": {
        "id",
        "calculation_id",
        "claim_id",
        "input_value",
        "unit",
        "currency",
        "conversion_rate",
        "created_at",
    },
    "reconciliation_assessments": {
        "id",
        "product_id",
        "field_key",
        "new_claim_id",
        "existing_claim_ids",
        "classification",
        "ai_explanation",
        "evidence_ids",
        "created_at",
        "resolved_approval_id",
    },
    "processing_jobs": {
        "id",
        "kind",
        "target_id",
        "idempotency_key",
        "state",
        "attempts",
        "max_attempts",
        "lease_owner",
        "lease_expires_at",
        "last_error",
        "created_at",
        "started_at",
        "finished_at",
    },
    "approval_records": {
        "id",
        "product_id",
        "activity",
        "actor",
        "human_name",
        "decision",
        "previous_value",
        "proposed_value",
        "final_value",
        "reason",
        "evidence_ids",
        "calculation_ids",
        "claim_id",
        "reconciliation_assessment_id",
        "at",
    },
}


@pytest.fixture
def schema_engine(isolated_env):
    from sqlalchemy import create_engine
    from backend.app.models import Base

    engine = create_engine("sqlite:///" + os.environ["DATABASE_PATH"])
    Base.metadata.create_all(engine)
    return engine


def _insert(engine, table, **values):
    from sqlalchemy import text

    columns = ", ".join(values)
    params = ", ".join(f":{name}" for name in values)
    with engine.begin() as conn:
        conn.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({params})"), values)


def _scalar(engine, sql, params=None):
    from sqlalchemy import text

    with engine.connect() as conn:
        return conn.execute(text(sql), params or {}).scalar()


def _manufacturer_id(engine):
    _insert(
        engine,
        "manufacturers",
        name="Avonbrook Precision Works (Example) Inc.",
        legal_address="77 Millrace Industrial Road, Stratford, ON",
    )
    return _scalar(engine, "SELECT id FROM manufacturers ORDER BY id")


def _product_id(engine, manufacturer_id, part_number="AMB-230"):
    _insert(
        engine,
        "products",
        manufacturer_id=manufacturer_id,
        part_number=part_number,
        customer_part_number="LH-SB-0230",
        name="TIG-welded aluminium sensor bracket",
    )
    return _scalar(
        engine,
        "SELECT id FROM products WHERE part_number = :pn",
        {"pn": part_number},
    )


def _document_id(engine, title):
    _insert(engine, "documents", title=title)
    return _scalar(engine, "SELECT id FROM documents WHERE title = :t", {"t": title})


def test_create_all_builds_full_spec_schema(schema_engine):
    from sqlalchemy import inspect

    inspector = inspect(schema_engine)
    # alembic_version is the migration chain's bookkeeping, not spec schema; the
    # test database is built by the chain (D-059) before create_all runs here.
    tables = set(inspector.get_table_names()) - {"alembic_version"}
    assert tables == EXPECTED_TABLES


def test_the_migration_keeps_the_cycle_foreign_keys_on_sqlite(tmp_path):
    """SQLite cannot ALTER ADD CONSTRAINT, so the baseline attaches them inline.

    Regression guard for the Postgres fix: the dialect branch must not quietly
    drop these two constraints from the schema V0 databases are built from.
    """
    from sqlalchemy import create_engine, inspect

    from backend.app.schema import upgrade_to_head

    path = tmp_path / "fk-cycle.sqlite"
    upgrade_to_head(str(path))
    engine = create_engine(f"sqlite:///{path}")
    try:
        inspector = inspect(engine)
        agent_fks = {
            column
            for fk in inspector.get_foreign_keys("agent_runs")
            for column in fk["constrained_columns"]
        }
        approval_fks = {
            column
            for fk in inspector.get_foreign_keys("approval_records")
            for column in fk["constrained_columns"]
        }
        assert "change_event_id" in agent_fks
        assert "reconciliation_assessment_id" in approval_fks
    finally:
        engine.dispose()


def test_core_columns_match_schema_spec(schema_engine):
    from sqlalchemy import inspect

    inspector = inspect(schema_engine)
    for table, expected in EXPECTED_COLUMNS.items():
        actual = {column["name"] for column in inspector.get_columns(table)}
        assert actual == expected, table


def test_part_number_is_unique(schema_engine):
    manufacturer_id = _manufacturer_id(schema_engine)
    _product_id(schema_engine, manufacturer_id, part_number="AMB-230")
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        _insert(
            schema_engine,
            "products",
            manufacturer_id=manufacturer_id,
            part_number="AMB-230",
            customer_part_number="OTHER",
            name="duplicate",
        )


def test_document_version_sha256_is_unique_per_tenant(schema_engine):
    """One manufacturer may not hold the same bytes twice; another may (D-075)."""
    first = _manufacturer_id(schema_engine)
    _insert(schema_engine, "manufacturers", name="Second Tenant Ltd")
    second = _scalar(
        schema_engine, "SELECT id FROM manufacturers WHERE name = 'Second Tenant Ltd'"
    )
    document_id = _document_id(schema_engine, "Fiche technique 6061-T6")
    other_document_id = _document_id(schema_engine, "Certificate of analysis")

    _insert(
        schema_engine,
        "document_versions",
        document_id=document_id,
        manufacturer_id=first,
        sha256="a" * 64,
        storage_key="v1_fiche.pdf",
    )
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        _insert(
            schema_engine,
            "document_versions",
            document_id=document_id,
            manufacturer_id=first,
            sha256="a" * 64,
            storage_key="v1_fiche_copy.pdf",
        )

    _insert(
        schema_engine,
        "document_versions",
        document_id=other_document_id,
        manufacturer_id=second,
        sha256="a" * 64,
        storage_key="v1_other_tenant.pdf",
    )


def test_document_version_version_no_defaults_to_one(schema_engine):
    manufacturer_id = _manufacturer_id(schema_engine)
    document_id = _document_id(schema_engine, "AMB-230 Product Spec Sheet")
    _insert(
        schema_engine,
        "document_versions",
        document_id=document_id,
        sha256="b" * 64,
        storage_key="v1_spec.pdf",
        ingest_status="queued",
    )
    assert (
        _scalar(
            schema_engine,
            "SELECT version_no FROM document_versions WHERE sha256 = :s",
            {"s": "b" * 64},
        )
        == 1
    )


def test_passport_version_unique_per_product_and_version_no(schema_engine):
    manufacturer_id = _manufacturer_id(schema_engine)
    product_id = _product_id(schema_engine, manufacturer_id)
    _insert(
        schema_engine,
        "passport_versions",
        product_id=product_id,
        public_id="unguessable-demo-token",
        version_no=1,
        payload="{}",
    )
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        _insert(
            schema_engine,
            "passport_versions",
            product_id=product_id,
            public_id="unguessable-demo-token",
            version_no=1,
            payload="{}",
        )
