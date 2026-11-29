"""memberships: the identity → tenant/role mapping (V1.1b, D-068)

One row per authenticated user. ``user_subject`` is the Supabase ``sub`` claim;
``manufacturer_id`` and ``role`` are ours, so a change in the provider (a new
token, a renamed user) cannot change authorization, and a role change here needs
no provider call.

No foreign key to ``auth.users``: that table exists only in Postgres, and the
suite (and every V0 environment) runs on SQLite. The provider owns user
lifecycle; this table owns membership, and a stale row for a deleted user is
refused by the token check before the row is ever read.

Revision ID: 0003_memberships
Revises: 0002_baseline_v0_schema
Create Date: 2026-11-29
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_memberships"
down_revision = "0002_baseline_v0_schema"
branch_labels = None
depends_on = None

ROLES_SQL = "role in ('manufacturer-admin', 'reviewer', 'read-only')"


def upgrade() -> None:
    op.create_table(
        "memberships",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_subject", sa.String(length=64), nullable=False),
        sa.Column("manufacturer_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(ROLES_SQL, name="ck_memberships_role"),
        sa.ForeignKeyConstraint(
            ["manufacturer_id"], ["manufacturers.id"], name="fk_memberships_manufacturer_id"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_subject", name="uq_memberships_user_subject"),
    )


def downgrade() -> None:
    op.drop_table("memberships")
