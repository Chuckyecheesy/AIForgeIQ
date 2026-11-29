"""V1.2 — durable agent runs (AT-019).

The investigation is a durable ``agent`` job: the event's run survives a worker
restart, a trace checkpointed before a crash stays readable, the retry appears as
its own run, and a request that dies mid-run does not leave the event stranded.
"""

import os
import sqlite3
from datetime import timedelta

from fastapi.testclient import TestClient

from backend.app.agent.graph import utcnow
from backend.app.config import Settings
from backend.app.ingestion.consumer import JobConsumer
from backend.app.jobs import claim_job, enqueue_agent
from backend.app.main import create_app
from backend.app.models import AgentRun, ChangeEvent, ProcessingJob
from tests.change_helpers import build_version_change
from tests.extraction_helpers import make_client


def _job_rows(kind="agent"):
    """Queue rows of one kind: a scenario's ingest jobs are not the agent's."""
    connection = sqlite3.connect(os.environ["DATABASE_PATH"])
    connection.row_factory = sqlite3.Row
    try:
        rows = [
            dict(row)
            for row in connection.execute("SELECT * FROM processing_jobs ORDER BY id")
        ]
    finally:
        connection.close()
    return [row for row in rows if row["kind"] == kind]


def test_investigate_runs_as_a_durable_agent_job(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
        event_id = scenario["change_event_id"]

        response = client.post(f"/api/change-events/{event_id}/investigate")
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "report_ready"

        jobs = _job_rows()
        assert len(jobs) == 1
        job = jobs[0]
        assert (job["kind"], job["target_id"]) == ("agent", event_id)
        assert job["idempotency_key"] == f"agent:change-event:{event_id}"
        assert (job["state"], job["attempts"]) == ("succeeded", 1)
        assert job["finished_at"]

        runs = client.get(f"/api/change-events/{event_id}/agent-runs").json()["agent_runs"]
        assert len(runs) == 1
        assert runs[0]["outcome"] == "report_ready"
        assert runs[0]["iterations"], "the trace is what a reader inspects"


def test_a_worker_restart_keeps_the_partial_trace_and_the_retry_finishes(isolated_env):
    """AT-019: kill the worker mid-loop, reclaim the lease, finish the work."""
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
    event_id = scenario["change_event_id"]

    settings = Settings(_env_file=None, jobs_consumer=False)
    with TestClient(create_app(settings)) as client:
        session = client.app.state.session_factory()
        try:
            job, _ = enqueue_agent(session, event_id, max_attempts=3)
            assert (
                claim_job(session, int(job.id), owner="crashed-worker", lease_seconds=60)
                is not None
            )
            # What the dead worker left behind: one checkpointed iteration and an
            # event still marked investigating.
            session.add(
                AgentRun(
                    change_event_id=event_id,
                    created_at=utcnow(),
                    iterations_used=1,
                    llm_profile="mock",
                    trace=[
                        {
                            "iteration": 1,
                            "tool": "get_document_versions",
                            "input": {},
                            "output": {"versions": [1, 2]},
                            "planner": "rule",
                        }
                    ],
                )
            )
            event = session.get(ChangeEvent, event_id)
            event.status = "investigating"
            running = session.get(ProcessingJob, int(job.id))
            running.lease_expires_at = utcnow() - timedelta(seconds=5)
            session.commit()
        finally:
            session.close()

        consumer = JobConsumer(client.app)
        assert consumer.recover() == (1, 0)
        assert consumer.run_once() == 1

        runs = client.get(f"/api/change-events/{event_id}/agent-runs").json()["agent_runs"]
        assert len(runs) == 2, runs
        interrupted = next(item for item in runs if item["outcome"] == "interrupted")
        assert interrupted["iterations"][0]["tool"] == "get_document_versions"
        assert "retried as a new run" in interrupted["error"]
        finished = next(item for item in runs if item["outcome"] == "report_ready")
        assert finished["iterations"]

        payload = client.get(f"/api/change-events/{event_id}").json()
        assert payload["status"] == "report_ready"
        assert payload["agent_run"]["outcome"] == "report_ready"
        assert [item["id"] for item in payload["agent_runs"]] == [
            item["id"] for item in runs
        ]
        assert _job_rows()[0]["state"] == "succeeded"


def test_worker_finishes_an_investigation_left_by_a_stopped_server(isolated_env):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
    event_id = scenario["change_event_id"]

    settings = Settings(_env_file=None, jobs_consumer=False)
    with TestClient(create_app(settings)) as client:
        session = client.app.state.session_factory()
        try:
            enqueue_agent(session, event_id, max_attempts=3)
        finally:
            session.close()
        assert _job_rows()[0]["state"] == "queued"

    # The server is gone; the job row is not.
    from backend.app.worker import main as worker_main

    assert worker_main(["--once"]) == 0
    assert _job_rows()[0]["state"] == "succeeded"

    with make_client() as client:
        event = client.get(f"/api/change-events/{event_id}").json()
        assert event["status"] == "report_ready"
        runs = client.get(f"/api/change-events/{event_id}/agent-runs").json()["agent_runs"]
        assert runs and runs[0]["iterations"]
        assert event["agent_run"]["outcome"] == "report_ready"


def test_a_failing_attempt_keeps_its_trace_and_returns_the_event_to_pending(
    isolated_env, monkeypatch
):
    with make_client() as client:
        scenario = build_version_change(client, isolated_env / "fixtures")
    event_id = scenario["change_event_id"]

    settings = Settings(_env_file=None, jobs_consumer=False, jobs_max_attempts=2)
    with TestClient(create_app(settings)) as client:
        session = client.app.state.session_factory()
        try:
            enqueue_agent(session, event_id, max_attempts=2)
        finally:
            session.close()

        from backend.app.ingestion import consumer as consumer_module

        def explode(app, change_event_id):
            session = app.state.session_factory()
            try:
                session.add(
                    AgentRun(
                        change_event_id=change_event_id,
                        created_at=utcnow(),
                        iterations_used=1,
                        llm_profile="mock",
                        trace=[
                            {
                                "iteration": 1,
                                "tool": "search_claims",
                                "output": {"claims": 0},
                                "planner": "rule",
                            }
                        ],
                    )
                )
                event = session.get(ChangeEvent, change_event_id)
                event.status = "investigating"
                session.commit()
            finally:
                session.close()
            raise RuntimeError("planner exploded")

        monkeypatch.setattr(consumer_module, "run_agent_investigation", explode)
        consumer = JobConsumer(client.app)

        assert consumer.run_once() == 1
        assert _job_rows()[0]["state"] == "queued"
        payload = client.get(f"/api/change-events/{event_id}").json()
        assert payload["status"] == "pending_confirmation"
        summary = payload["agent_runs"][0]
        assert summary["outcome"] == "interrupted"
        assert "planner exploded" in summary["error"]
        runs = client.get(f"/api/change-events/{event_id}/agent-runs").json()["agent_runs"]
        assert runs[0]["iterations"][0]["tool"] == "search_claims"

        assert consumer.run_once() == 1
        job = _job_rows()[0]
        assert job["state"] == "failed"
        assert job["attempts"] == 2
