"""The Postgres harness refuses an unmarked database before it empties it."""

import pytest

from tests.postgres_harness import (
    MARKER_ENV,
    UnsafeDatabaseError,
    assert_test_database,
    check_test_database,
    database_name,
)

# The project's own database: the name is what Supabase creates by default, and
# it is exactly the one that must never be truncated.
PROJECT_URL = (
    "postgresql+psycopg://postgres.roxswlnlhqftvgwcjfdx:s3cret@"
    "aws-2-us-east-1.pooler.supabase.com:5432/postgres"
)


def test_the_project_database_is_refused():
    with pytest.raises(UnsafeDatabaseError) as caught:
        assert_test_database(PROJECT_URL, environ={})
    message = str(caught.value)
    assert "postgres" in message
    assert MARKER_ENV in message, "the refusal must say how to mark a scratch database"


def test_the_refusal_does_not_echo_the_credential():
    """A guard that quotes the URL would commit the sin it is guarding against."""
    with pytest.raises(UnsafeDatabaseError) as caught:
        assert_test_database(PROJECT_URL, environ={})
    message = str(caught.value)
    assert "s3cret" not in message
    assert PROJECT_URL not in message


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://postgres.ref:pw@aws-0-us-east-1.pooler.supabase.com:5432/postgres_test",
        "postgresql+psycopg://postgres.ref:pw@aws-0-us-east-1.pooler.supabase.com:5432/aiforgeiq_test",
        "postgresql+psycopg://postgres.ref:pw@localhost:5432/TEST_DB",
    ],
)
def test_a_test_named_database_is_allowed(url):
    allowed, reason = check_test_database(url, environ={})
    assert allowed, reason


def test_the_escape_hatch_is_explicit_and_per_run():
    assert not check_test_database(PROJECT_URL, environ={})[0]
    allowed, reason = check_test_database(PROJECT_URL, environ={MARKER_ENV: "1"})
    assert allowed
    assert MARKER_ENV in reason
    # Only an affirmative value counts; a stray empty variable is not a licence.
    for value in ("", "0", "false", "no"):
        assert not check_test_database(PROJECT_URL, environ={MARKER_ENV: value})[0]


def test_unnamed_database_is_refused():
    with pytest.raises(UnsafeDatabaseError):
        assert_test_database("postgresql+psycopg://postgres.ref:pw@host:5432", environ={})


def test_database_name_reads_the_database_not_the_host():
    assert database_name(PROJECT_URL) == "postgres"
    assert database_name("postgresql://u:p@test.example.com:5432/prod") == "prod"
    assert database_name("postgresql://u:p@host:5432/") == ""
