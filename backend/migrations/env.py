"""Alembic environment.

The database is resolved from configuration, so a migration targets exactly the
database the application would open. There is no URL in ``alembic.ini`` and no
credential in the repository.

Resolution order (V1.1b):
1. ``config.attributes["database_path"]`` — what ``upgrade_to_head`` and the test
   fixtures pass, so a suite run can never be redirected to a remote database by
   a developer's ``.env``.
2. ``config.attributes["database_url"]`` or ``DATABASE_URL`` — the citation for
   a deploy that migrates Postgres.
3. ``Settings`` — ``DATABASE_URL`` from ``.env`` when set, else ``DATABASE_PATH``.

``batch_alter_table`` support is enabled only for SQLite: SQLite cannot
``ALTER TABLE`` an existing column, so Alembic copies and rebuilds the table
instead. Postgres does not need it, and batch mode there would rewrite tables
rather than alter them.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(BACKEND_DIR.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR.parent))

from backend.app.config import Settings
from backend.app.models import Base

config = context.config
target_metadata = Base.metadata


def _sqlite_url(path_value) -> str:
    path = Path(path_value)
    if not path.is_absolute():
        # A relative DATABASE_PATH means "relative to the repository root", which
        # is where the app runs; resolving it here keeps `alembic` from creating
        # a second database under backend/ when invoked from that directory.
        path = BACKEND_DIR.parent / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def database_url() -> str:
    explicit_path = config.attributes.get("database_path")
    if explicit_path:
        return _sqlite_url(explicit_path)
    # A DATABASE_PATH exported by a script (demo.sh, dev.sh, a one-off check) is
    # a deliberate request for that SQLite file and outranks a DATABASE_URL that
    # happens to sit in .env; otherwise those scripts would migrate the remote
    # database by surprise.
    env_path = os.environ.get("DATABASE_PATH")
    if env_path:
        return _sqlite_url(env_path)
    explicit_url = config.attributes.get("database_url")
    settings = Settings()
    if explicit_url:
        return str(explicit_url)
    # The session pooler is the migration target when it is configured: the
    # application URL is the transaction pooler, which does not preserve the
    # session behaviour migrations rely on (D-071).
    if settings.migration_database_url:
        return settings.migration_database_url
    if settings.database_url:
        return settings.database_url
    return _sqlite_url(settings.database_path)


def run_migrations_offline() -> None:
    url = database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = database_url()
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=url.startswith("sqlite"),
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
