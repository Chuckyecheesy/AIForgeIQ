"""create processing_jobs

The first tracked schema change after V0 shipped. ``processing_jobs`` is the
durable queue row (V1.2): one row per unit of background work, carrying its
idempotency key, attempt count and lease, so work survives a process restart
instead of dying with the thread that started it.

The upgrade is guarded: a database created by ``create_all`` after the model
landed already has the table, and applying this revision to it must be a no-op
rather than an error.

Revision ID: 0001_processing_jobs
Revises:
Create Date: 2026-11-29

"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_processing_jobs"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "processing_jobs" in inspector.get_table_names():
        return
    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(), nullable=False, unique=True),
        sa.Column("state", sa.String(), nullable=False, server_default=sa.text("'queued'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("lease_owner", sa.String(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_processing_jobs_state", "processing_jobs", ["state"])


def downgrade() -> None:
    op.drop_index("ix_processing_jobs_state", table_name="processing_jobs")
    op.drop_table("processing_jobs")
