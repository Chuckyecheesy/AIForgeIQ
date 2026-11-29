"""tenant-scoped document_versions.sha256 (AT-017, D-075)

V0 treated "same bytes = same version" as a global rule, which is right for one
manufacturer and wrong for several: two tenants may legitimately hold the same
supplier certificate, and the global unique constraint made the second upload
fail at the database rather than succeed in its own corpus.

The tenant is denormalized onto the row (`manufacturer_id`), backfilled through
documents -> products -> manufacturers, and the unique constraint moves to
(manufacturer_id, sha256). Unowned documents keep a NULL tenant and therefore sit
outside the constraint — a scoped upload always names a product, so anything a
tenant can create has a tenant here.

Revision ID: 0004_tenant_scoped_sha256
Revises: 0003_memberships
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_tenant_scoped_sha256"
down_revision = "0003_memberships"
branch_labels = None
depends_on = None

# Postgres named the implicit constraint after the table and column.
LEGACY_UNIQUE = "document_versions_sha256_key"
NEW_UNIQUE = "uq_document_versions_tenant_sha256"
NEW_FOREIGN_KEY = "fk_document_versions_manufacturer_id"

BACKFILL = """
update document_versions
set manufacturer_id = (
    select products.manufacturer_id
    from documents
    join products on products.id = documents.product_id
    where documents.id = document_versions.document_id
)
where manufacturer_id is null
"""


def _old_table() -> sa.Table:
    """The table as it exists before this revision, for SQLite's batch rebuild.

    SQLite cannot drop a table-level UNIQUE constraint in place, so the batch
    recreation needs the source shape. `sha256` is deliberately not unique here:
    omitting it is what drops the old constraint on the rebuild.
    """
    metadata = sa.MetaData()
    return sa.Table(
        "document_versions",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("sha256", sa.String(), nullable=False),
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
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
    )


def upgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.add_column(
            "document_versions", sa.Column("manufacturer_id", sa.Integer(), nullable=True)
        )
        op.execute(BACKFILL)
        op.drop_constraint(LEGACY_UNIQUE, "document_versions", type_="unique")
        op.create_foreign_key(
            NEW_FOREIGN_KEY, "document_versions", "manufacturers", ["manufacturer_id"], ["id"]
        )
        op.create_unique_constraint(
            NEW_UNIQUE, "document_versions", ["manufacturer_id", "sha256"]
        )
        return

    # SQLite: one batch rebuild adds the column and the scoped constraint while
    # dropping the inline UNIQUE on sha256.
    with op.batch_alter_table(
        "document_versions", copy_from=_old_table(), recreate="always"
    ) as batch:
        batch.add_column(sa.Column("manufacturer_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            NEW_FOREIGN_KEY, "manufacturers", ["manufacturer_id"], ["id"]
        )
        batch.create_unique_constraint(NEW_UNIQUE, ["manufacturer_id", "sha256"])
    op.execute(BACKFILL)


def downgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        op.drop_constraint(NEW_UNIQUE, "document_versions", type_="unique")
        op.drop_constraint(NEW_FOREIGN_KEY, "document_versions", type_="foreignkey")
        op.drop_column("document_versions", "manufacturer_id")
        op.create_unique_constraint(LEGACY_UNIQUE, "document_versions", ["sha256"])
        return

    # The old shape cannot be restored while duplicates exist; a downgrade with
    # cross-tenant copies in place fails loudly rather than deleting rows.
    with op.batch_alter_table(
        "document_versions", copy_from=_new_table(), recreate="always"
    ) as batch:
        batch.drop_constraint(NEW_UNIQUE, type_="unique")
        batch.drop_constraint(NEW_FOREIGN_KEY, type_="foreignkey")
        batch.drop_column("manufacturer_id")
        batch.create_unique_constraint(LEGACY_UNIQUE, ["sha256"])


def _new_table() -> sa.Table:
    metadata = sa.MetaData()
    return sa.Table(
        "document_versions",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("manufacturer_id", sa.Integer()),
        sa.Column("version_no", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("sha256", sa.String(), nullable=False),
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
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"]),
        sa.ForeignKeyConstraint(
            ["manufacturer_id"], ["manufacturers.id"], name=NEW_FOREIGN_KEY
        ),
        sa.UniqueConstraint("manufacturer_id", "sha256", name=NEW_UNIQUE),
    )
