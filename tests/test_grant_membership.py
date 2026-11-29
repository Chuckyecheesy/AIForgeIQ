"""The grant script: one row, created once, corrected in place (V1.1b)."""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import select

REPO_ROOT = Path(__file__).resolve().parents[1]
SUBJECT = "5b0f2c9e-6a4d-4f0e-9d38-1f7a2c3b4d5e"


def load_grant_script():
    path = REPO_ROOT / "scripts" / "grant_membership.py"
    spec = importlib.util.spec_from_file_location("grant_membership_script", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def session(isolated_env):
    from backend.app.config import Settings
    from backend.app.db import make_engine, make_session_factory
    from backend.app.models import Manufacturer

    settings = Settings()
    engine = make_engine(settings.database_path, settings.database_url)
    factory = make_session_factory(engine)
    with factory() as db:
        manufacturer = Manufacturer(name="Avonbrook Precision Works (Example) Inc.")
        db.add(manufacturer)
        db.commit()
        yield db, manufacturer.id
    engine.dispose()


def test_grant_creates_then_leaves_the_row_alone(session):
    from backend.app.models import Membership

    db, manufacturer_id = session
    grant = load_grant_script().grant

    assert (
        grant(
            db,
            subject=SUBJECT,
            email="operator@example.com",
            manufacturer_id=manufacturer_id,
        )
        == "created"
    )
    # A second run finds the row already right and writes nothing.
    assert (
        grant(
            db,
            subject=SUBJECT,
            email="operator@example.com",
            manufacturer_id=manufacturer_id,
        )
        == "unchanged"
    )

    rows = db.scalars(select(Membership)).all()
    assert len(rows) == 1
    assert rows[0].role == "manufacturer-admin"
    assert rows[0].manufacturer_id == manufacturer_id


def test_grant_corrects_a_changed_role_in_place(session):
    from backend.app.models import Membership

    db, manufacturer_id = session
    grant = load_grant_script().grant
    grant(db, subject=SUBJECT, email="operator@example.com", manufacturer_id=manufacturer_id)

    assert (
        grant(
            db,
            subject=SUBJECT,
            email="operator@example.com",
            manufacturer_id=manufacturer_id,
            role="reviewer",
        )
        == "updated"
    )

    rows = db.scalars(select(Membership)).all()
    assert len(rows) == 1, "a subject has one row; the role is corrected, not duplicated"
    assert rows[0].role == "reviewer"


def test_granted_row_is_what_resolves_the_principal(session):
    """The point of the row: a verified subject becomes that tenant and role."""
    from backend.app.authn import TokenClaims, principal_for

    db, manufacturer_id = session
    load_grant_script().grant(
        db, subject=SUBJECT, email="operator@example.com", manufacturer_id=manufacturer_id
    )

    principal = principal_for(db, TokenClaims(subject=SUBJECT, email="operator@example.com"))
    assert principal is not None
    assert principal.tenant_id == manufacturer_id
    assert principal.role == "manufacturer-admin"
    # An unlisted subject resolves to nobody, not to a default tenant.
    assert principal_for(db, TokenClaims(subject="7f1c2b3a-0000-4000-8000-000000000000")) is None


def test_a_subject_is_checked_against_auth_when_that_schema_is_readable(session):
    """A typo'd UUID must be caught before it becomes an admin of a tenant."""
    db, _ = session
    script = load_grant_script()

    # SQLite has no Supabase auth schema: "cannot check" is None, never False,
    # so a local run is not blocked by a schema this script does not own.
    assert script.auth_user_exists(db, SUBJECT) is None


def test_script_refuses_a_subject_that_is_not_a_uuid():
    script = load_grant_script()
    with pytest.raises(SystemExit):
        script.normalize_subject("operator@example.com")
    with pytest.raises(SystemExit):
        script.normalize_email("operator")
