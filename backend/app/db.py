"""Engine construction, shared by the app, the worker and the tests.

V0 is SQLite and stays that way by default (policy 3). ``DATABASE_URL`` is the
V1.1b door out: when it is set the engine talks to Postgres through the Supabase
pooler, and nothing above this module changes — the provider/storage/database
boundary policy 5 protects stays where it was.

One Postgres detail lives here because it is a connection-level fact, not a
business rule: Supavisor's transaction pooler (port 6543) multiplexes statements
across server connections, so psycopg's prepared statements must be off or the
second statement on a reused connection fails.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker


def resolve_url(database_path=None, database_url: str | None = None) -> str:
    """The URL an engine should use: an explicit URL wins, else SQLite."""
    if database_url:
        return database_url
    return f"sqlite:///{Path(database_path)}"


def make_engine(database_path=None, database_url: str | None = None) -> Engine:
    url = resolve_url(database_path, database_url)
    if url.startswith("sqlite"):
        path = Path(database_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url)

    connect_args: dict = {}
    if url.startswith("postgresql+psycopg"):
        # Transaction-mode pooling: no server-side prepared statements.
        connect_args["prepare_threshold"] = None
    # A Lambda process is short-lived and many run at once, so the *client* pool
    # stays tiny; Supavisor is the real pool. pool_pre_ping costs one cheap round
    # trip and saves the first request after an idle period.
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=0,
        connect_args=connect_args,
    )


def make_session_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)
