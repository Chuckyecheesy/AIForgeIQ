"""V1.2 — durable processing jobs (AT-019).

The queue's contract, tested directly: one row per idempotency key, a claim that
only one owner can win, a lease that a restart can reclaim, retries bounded by
``max_attempts``, and the unchanged HTTP contract — ``POST /process`` returns
200 with ``queued_versions`` while the work runs from a job row.
"""

from backend.app.ingestion.consumer import JobConsumer
from tests.dbtest import connect, make_engine

TERMINAL = {"complete", "failed", "unparseable", "parked"}


def _job_rows():
    connection = connect()
    try:
        return [
            dict(row)
            for row in connection.execute("SELECT * FROM processing_jobs ORDER BY id")
        ]
    finally:
        connection.close()


def _version_status(version_id):
    connection = connect()
    try:
        row = connection.execute(
            "SELECT ingest_status FROM document_versions WHERE id = ?", (version_id,)
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    return row["ingest_status"]


def _session():
    from backend.app.db import make_session_factory
    from backend.app.models import Base

    engine = make_engine()
    Base.metadata.create_all(engine)
    return make_session_factory(engine)()


def test_enqueue_is_idempotent_per_version():
    from backend.app.jobs import enqueue_ingest

    session = _session()
    try:
        first, created = enqueue_ingest(session, 101)
        again, created_again = enqueue_ingest(session, 101)
        assert created is True
        assert created_again is False
        assert first.id == again.id
        assert first.idempotency_key == "ingest:version:101"
        assert first.kind == "ingest"
        assert first.target_id == 101
        assert [row["state"] for row in _job_rows()] == ["queued"]
    finally:
        session.close()


def test_claim_is_exclusive_and_only_the_lease_owner_may_finish():
    from backend.app.jobs import claim_next, complete_job, enqueue_ingest

    session = _session()
    try:
        job, _ = enqueue_ingest(session, 102)
        claimed = claim_next(session, owner="worker-a", lease_seconds=60)
        assert claimed is not None
        assert claimed.id == job.id
        assert claimed.state == "running"
        assert claimed.attempts == 1
        assert claimed.lease_owner == "worker-a"
        assert claimed.lease_expires_at is not None

        assert claim_next(session, owner="worker-b", lease_seconds=60) is None
        assert complete_job(session, job.id, owner="worker-b") is False
        assert complete_job(session, job.id, owner="worker-a") is True

        row = _job_rows()[0]
        assert row["state"] == "succeeded"
        assert row["attempts"] == 1
        assert row["finished_at"]
        assert row["lease_owner"] is None
    finally:
        session.close()


def test_expired_lease_returns_the_job_to_the_queue():
    from datetime import timedelta

    from backend.app.jobs import claim_next, enqueue_ingest, recover_expired, utcnow

    session = _session()
    try:
        job, _ = enqueue_ingest(session, 103, max_attempts=3)
        assert claim_next(session, owner="worker-a", lease_seconds=60) is not None
        job.lease_expires_at = utcnow() - timedelta(seconds=1)
        session.commit()

        requeued, failed = recover_expired(session)
        assert (requeued, failed) == (1, 0)
        row = _job_rows()[0]
        assert row["state"] == "queued"
        assert row["attempts"] == 1
        assert row["last_error"] == "lease expired"

        reclaimed = claim_next(session, owner="worker-b", lease_seconds=60)
        assert reclaimed is not None
        assert reclaimed.id == job.id
        assert reclaimed.attempts == 2
    finally:
        session.close()


def test_exhausted_budget_fails_instead_of_looping():
    from datetime import timedelta

    from backend.app.jobs import claim_next, enqueue_ingest, recover_expired, utcnow

    session = _session()
    try:
        job, _ = enqueue_ingest(session, 104, max_attempts=1)
        assert claim_next(session, owner="worker-a", lease_seconds=60) is not None
        job = session.get(type(job), job.id)
        job.lease_expires_at = utcnow() - timedelta(seconds=1)
        session.commit()

        requeued, failed = recover_expired(session)
        assert (requeued, failed) == (0, 1)
        row = _job_rows()[0]
        assert row["state"] == "failed"
        assert row["finished_at"]
    finally:
        session.close()


def test_a_failed_job_is_retried_as_the_same_row_not_a_duplicate():
    from backend.app.jobs import claim_next, enqueue_ingest, fail_job

    session = _session()
    try:
        job, _ = enqueue_ingest(session, 105, max_attempts=1)
        assert claim_next(session, owner="worker-a", lease_seconds=60) is not None
        assert fail_job(session, job.id, "provider exploded", owner="worker-a") is True
        assert _job_rows()[0]["state"] == "failed"

        requeued, should_run = enqueue_ingest(session, 105, max_attempts=2)
        assert should_run is True
        assert requeued.id == job.id
        row = _job_rows()[0]
        assert row["state"] == "queued"
        assert row["attempts"] == 0
        assert row["max_attempts"] == 2
        assert len(_job_rows()) == 1
    finally:
        session.close()


def test_http_enqueues_one_durable_job_and_the_consumer_completes_it(tmp_path):
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from tests.extraction_helpers import create_product, process, upload, wait_for_versions
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    settings = Settings(_env_file=None, llm_profile="off")
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        uploaded = upload(
            client, tmp_path / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        queued = process(client, product_id)
        assert queued == [uploaded["version_id"]]
        # A repeated request adds no second job for the same version.
        assert client.post("/api/products/%d/process" % product_id).status_code == 200
        wait_for_versions(client, queued)

    rows = _job_rows()
    assert len(rows) == 1
    assert rows[0]["idempotency_key"] == "ingest:version:%d" % uploaded["version_id"]
    assert rows[0]["state"] == "succeeded"
    assert rows[0]["attempts"] == 1
    assert rows[0]["finished_at"]
    assert _version_status(uploaded["version_id"]) in TERMINAL


def test_worker_entry_point_drains_a_queue_left_by_a_stopped_server(tmp_path):
    """AT-019: work queued by an HTTP process that then dies still gets done."""
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from tests.extraction_helpers import create_product, process, upload
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    settings = Settings(_env_file=None, llm_profile="off", jobs_consumer=False)
    with TestClient(create_app(settings)) as client:
        product_id = create_product()
        uploaded = upload(
            client, tmp_path / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        queued = process(client, product_id)
        assert queued == [uploaded["version_id"]]
        assert _job_rows()[0]["state"] == "queued"

    # The server is gone; only the row remains.
    from backend.app.worker import main as worker_main

    assert worker_main(["--once"]) == 0
    row = _job_rows()[0]
    assert row["state"] == "succeeded"
    assert _version_status(uploaded["version_id"]) in TERMINAL


def test_a_failed_attempt_requeues_then_fails_and_stamps_the_version(
    tmp_path, monkeypatch
):
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.ingestion import consumer as consumer_module
    from backend.app.main import create_app
    from tests.extraction_helpers import create_product, process, upload
    from tests.fixtures.make_fixtures import make_all

    make_all(tmp_path / "fixtures")
    settings = Settings(
        _env_file=None, llm_profile="off", jobs_consumer=False, jobs_max_attempts=2
    )
    with TestClient(create_app(settings)) as client:

        def explode(app, version_id):
            raise RuntimeError("provider exploded")

        monkeypatch.setattr(consumer_module, "process_version", explode)

        product_id = create_product()
        uploaded = upload(
            client, tmp_path / "fixtures" / "product_spec_sheet.pdf", product_id
        )
        process(client, product_id)

        consumer = JobConsumer(client.app)
        assert consumer.run_once() == 1
        row = _job_rows()[0]
        assert row["state"] == "queued"
        assert row["attempts"] == 1
        assert "provider exploded" in row["last_error"]
        assert row["finished_at"] is None
        assert _version_status(uploaded["version_id"]) == "queued"

        assert consumer.run_once() == 1
        row = _job_rows()[0]
        assert row["state"] == "failed"
        assert row["attempts"] == 2
        assert row["finished_at"]
        assert _version_status(uploaded["version_id"]) == "failed"


def test_job_for_a_vanished_version_fails_without_retrying():
    """A missing target cannot be fixed by trying again: one attempt, then failed."""
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.jobs import enqueue_ingest
    from backend.app.main import create_app

    settings = Settings(_env_file=None, llm_profile="off", jobs_consumer=False)
    with TestClient(create_app(settings)) as client:
        session = client.app.state.session_factory()
        try:
            enqueue_ingest(session, 999999, max_attempts=3)
        finally:
            session.close()
        assert JobConsumer(client.app).run_once() == 1

    row = _job_rows()[0]
    assert row["state"] == "failed"
    assert row["attempts"] == 1
    assert row["last_error"] == "document version not found"
    assert row["finished_at"]


def test_investigate_leases_its_job_before_anyone_can_claim_it():
    """The job a request runs itself is never visible as `queued` (the AT-033 race).

    `/investigate` queues and runs one agent job in-request. Committing the row as
    `queued` and claiming it afterwards left a window in which the in-process
    consumer — which also runs `agent` jobs — could take it; the request then
    answered 409 for an investigation that was running under another owner. That
    is how AT-033 failed only on the SQLite CI job. The row is written already
    leased, so a consumer can only ever find abandoned work.
    """
    from backend.app.jobs import claim_agent_job, claim_next

    session = _session()
    other_process = _session()
    try:
        job = claim_agent_job(session, 4242, owner="request", lease_seconds=60)
        assert job is not None
        assert job.state == "running"
        assert job.lease_owner == "request"
        assert job.attempts == 1

        # Nothing is queued for the consumer to take, here or in another process.
        assert claim_next(other_process, owner="consumer", lease_seconds=60) is None
        # And a second request cannot start a second run of the same event.
        assert claim_agent_job(session, 4242, owner="other", lease_seconds=60) is None
    finally:
        other_process.close()
        session.close()


def test_a_queued_retry_is_claimable_but_a_finished_run_is_not():
    from backend.app.jobs import claim_agent_job, complete_job, fail_job

    session = _session()
    try:
        job = claim_agent_job(session, 4243, owner="first", lease_seconds=60)
        assert job is not None
        # A retryable failure puts the row back on the queue with its attempt spent.
        fail_job(session, int(job.id), "transient", owner="first")

        retried = claim_agent_job(session, 4243, owner="second", lease_seconds=60)
        assert retried is not None and int(retried.id) == int(job.id)
        assert retried.state == "running" and retried.lease_owner == "second"
        assert retried.attempts == 2

        complete_job(session, int(job.id), owner="second")
        # An event that already has a report is not investigated twice.
        assert claim_agent_job(session, 4243, owner="third", lease_seconds=60) is None
    finally:
        session.close()
