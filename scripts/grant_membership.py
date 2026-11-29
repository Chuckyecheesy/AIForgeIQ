"""Grant an Auth user access to a manufacturer (V1.1b, D-068).

The membership row is the only place tenant and role come from: a verified
Supabase token supplies a subject, and this row turns that subject into
``(manufacturer_id, role)``. Creating the Auth user is the owner's action in the
Supabase dashboard; this script is the row that follows it.

Idempotent by design — it is run by hand, often twice:

* no row for the subject  → inserted;
* a row that already says the same thing → left alone (``unchanged``);
* a row that differs (role, tenant, email) → updated in place, never duplicated,
  because ``memberships.user_subject`` is unique and a second insert would fail.

    uv run --project backend python scripts/grant_membership.py \\
        --user 5b0f2c9e-6a4d-4f0e-9d38-1f7a2c3b4d5e \\
        --email operator@example.com

``--manufacturer`` defaults to the seeded tenant (1) and ``--role`` to
``manufacturer-admin``; the three roles are the ones the server checks.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from backend.app.config import Settings
from backend.app.db import make_engine, make_session_factory
from backend.app.models import Manufacturer, Membership
from backend.app.tenancy import MANUFACTURER_ADMIN, ROLES

CREATED = "created"
UPDATED = "updated"
UNCHANGED = "unchanged"


def normalize_subject(value: str) -> str:
    """The provider's ``sub`` is a UUID; anything else is a typo, not a subject."""
    try:
        return str(uuid.UUID(value.strip()))
    except (ValueError, AttributeError) as exc:
        raise SystemExit(f"--user must be the Auth user's UUID (sub), got {value!r}") from exc


def auth_user_exists(session, subject: str) -> bool | None:
    """Whether Supabase Auth knows this subject; ``None`` when it cannot be read.

    A typo'd UUID would write a membership nobody can ever sign in with — the row
    looks fine and fails only at sign-in, or worse, sits there as an admin of the
    tenant. Checking costs one indexed read. The auth schema is not ours, so a
    missing schema or an unprivileged role means "cannot check", not "refuse".
    """
    try:
        row = session.execute(
            text("select 1 from auth.users where id::text = :subject"),
            {"subject": subject},
        ).first()
    except SQLAlchemyError:
        return None
    return row is not None


def normalize_email(value: str) -> str:
    email = (value or "").strip()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise SystemExit(f"--email must be the user's address, got {value!r}")
    return email


def grant(
    session,
    *,
    subject: str,
    email: str,
    manufacturer_id: int,
    role: str = MANUFACTURER_ADMIN,
) -> str:
    """Create or update one membership row; return created/updated/unchanged."""
    if role not in ROLES:
        raise SystemExit(f"unknown role {role!r}; expected one of {', '.join(ROLES)}")
    manufacturer = session.get(Manufacturer, manufacturer_id)
    if manufacturer is None:
        raise SystemExit(f"no manufacturer with id {manufacturer_id}")

    row = session.scalars(
        select(Membership).where(Membership.user_subject == subject)
    ).first()
    if row is None:
        session.add(
            Membership(
                user_subject=subject,
                manufacturer_id=manufacturer_id,
                role=role,
                email=email,
            )
        )
        session.commit()
        return CREATED

    changes = {
        "manufacturer_id": manufacturer_id,
        "role": role,
        "email": email,
    }
    if all(getattr(row, name) == value for name, value in changes.items()):
        return UNCHANGED
    for name, value in changes.items():
        setattr(row, name, value)
    session.commit()
    return UPDATED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Grant (or correct) one Auth user's manufacturer membership."
    )
    parser.add_argument("--user", required=True, help="the Auth user's UUID (sub claim)")
    parser.add_argument("--email", required=True, help="the user's email, for display")
    parser.add_argument(
        "--manufacturer",
        type=int,
        default=1,
        help="manufacturer id to grant (default: 1, the seeded tenant)",
    )
    parser.add_argument(
        "--role",
        default=MANUFACTURER_ADMIN,
        choices=ROLES,
        help=f"role to grant (default: {MANUFACTURER_ADMIN})",
    )
    args = parser.parse_args(argv)

    subject = normalize_subject(args.user)
    email = normalize_email(args.email)

    settings = Settings()
    engine = make_engine(settings.database_path, settings.database_url)
    try:
        with make_session_factory(engine)() as session:
            exists = auth_user_exists(session, subject)
            if exists is False:
                raise SystemExit(
                    f"Supabase Auth has no user {subject}; copy the UUID from "
                    "Authentication → Users, and nothing was written"
                )
            if exists is None:
                print("note: auth.users is not readable here, so the subject was not verified")
            outcome = grant(
                session,
                subject=subject,
                email=email,
                manufacturer_id=args.manufacturer,
                role=args.role,
            )
            row = session.scalars(
                select(Membership).where(Membership.user_subject == subject)
            ).first()
            manufacturer = session.get(Manufacturer, row.manufacturer_id)
            print(f"membership: {outcome}")
            print(f"  subject      {row.user_subject}")
            print(f"  email        {row.email}")
            print(f"  role         {row.role}")
            print(f"  manufacturer {row.manufacturer_id} · {manufacturer.name}")
            # Masked: a connection string carries the database password.
            print(f"  database     {settings.database_target}")
    except OperationalError as exc:
        raise SystemExit(
            f"the schema is not there ({exc.orig}); run "
            "`uv run --project backend alembic -c backend/alembic.ini upgrade head` first"
        ) from exc
    finally:
        engine.dispose()

    if outcome != UNCHANGED:
        print(f"sign in as {email} to use it — the row is the only source of tenant and role.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
