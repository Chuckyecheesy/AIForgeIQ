"""Alembic environment.

The database is resolved from ``DATABASE_PATH`` through ``backend.app.config``,
so a migration targets exactly the database the application would open: the
value from the environment, otherwise ``.env``, otherwise the default. There is
no URL in ``alembic.ini`` and no credential in the repository.

``batch_alter_table`` support is enabled for every migration because SQLite
cannot ``ALTER TABLE`` an existing column; Alembic copies and rebuilds the table
instead, which is what lets the demo database keep its rows across a schema
change.
"""

from __future__ import annotations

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


def database_url() -> str:
    """The same resolution order the app uses: env var, then .env, then default."""
    explicit = config.attributes.get("database_path")
    path = Path(explicit) if explicit else Path(Settings().database_path)
    if not path.is_absolute():
        # A relative DATABASE_PATH means "relative to the repository root", which
        # is where the app runs; resolving it here keeps `alembic` from creating
        # a second database under backend/ when invoked from that directory.
        path = BACKEND_DIR.parent / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url())
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
