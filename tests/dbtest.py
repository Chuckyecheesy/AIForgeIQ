"""The database under test, opened directly by a test.

Several suites seed rows or assert on them with raw SQL instead of going through
the API. Those helpers used to open ``sqlite3.connect(os.environ["DATABASE_PATH"])``
— correct for the default run, impossible for the opt-in Postgres one, because
that run must delete ``DATABASE_PATH`` (an exported SQLite path outranks
``DATABASE_URL``, D-074). A suite that seeds one database while the app writes to
another is not a test of anything.

So there is one place that answers "which database is this test run using":

* default — the throwaway SQLite file in ``DATABASE_PATH``;
* ``TEST_POSTGRES_URL`` set — that Postgres database, the same one the app and
  the migration chain use.

The wrapper translates ``?`` placeholders to psycopg's ``%s`` and leaves
single-quoted literals alone, so the suites keep one set of SQL. Values for
``JSON`` columns go through :func:`json_param` (SQLite wants text, psycopg wants
its ``Json`` adapter) and come back through :func:`as_json` (SQLite hands back
text, psycopg hands back a decoded object) — the two differences that actually
bite when a suite changes database.
"""

from __future__ import annotations

import json
import os
import sqlite3
from typing import Self

POSTGRES_ENV = "TEST_POSTGRES_URL"


def is_postgres() -> bool:
    """Is the app under test talking to Postgres right now?

    The question is not "was this run opted into Postgres" but "which database
    would ``Settings`` choose here", and those differ: a ``DATABASE_PATH``
    exported by the current test wins over ``DATABASE_URL`` (D-074), which is how
    ``isolated_env`` keeps a test on its own throwaway file even during the opt-in
    Postgres run. Answering it any other way seeds one database while the API
    reads another, and every assertion afterwards fails with "not found".
    """
    if os.environ.get("DATABASE_PATH"):
        return False
    return bool((os.environ.get(POSTGRES_ENV) or "").strip())


def database_url() -> str:
    return os.environ[POSTGRES_ENV]


def _libpq_url(url: str) -> str:
    """The same database in the form libpq/psycopg accepts.

    ``TEST_POSTGRES_URL`` is a SQLAlchemy URL (``postgresql+psycopg://…``)
    because the app and Alembic consume it. psycopg wants libpq conninfo, which
    does not know the ``+psycopg`` driver suffix.
    """
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def _translate(sql: str) -> str:
    """``?`` placeholders for psycopg, leaving quoted text untouched."""
    translated: list[str] = []
    in_literal = False
    for character in sql:
        if character == "'":
            in_literal = not in_literal
            translated.append(character)
        elif character == "?" and not in_literal:
            translated.append("%s")
        else:
            translated.append(character)
    return "".join(translated)


class _PostgresConnection:
    """The slice of the sqlite3 connection API these helpers actually use."""

    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, sql: str, params=()):
        return self._connection.execute(_translate(sql), params)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


def connect():
    """A connection to the database the app under test is using."""
    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        return _PostgresConnection(
            psycopg.connect(_libpq_url(database_url()), row_factory=dict_row)
        )
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    return connection


def json_param(value):
    """A value for a ``JSON`` column, in the form this database accepts."""
    if is_postgres():
        from psycopg.types.json import Json

        return Json(value)
    return json.dumps(value)


def as_json(value):
    """A decoded value read from a ``JSON`` column, whichever database answered."""
    if value is None or isinstance(value, (dict, list)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode()
    return json.loads(value)


def make_engine():
    """An engine on the database under test, for suites that need a session."""
    from backend.app.db import make_engine as _make_engine

    if is_postgres():
        return _make_engine(None, database_url=database_url())
    return _make_engine(os.environ["DATABASE_PATH"])
