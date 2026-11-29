"""Consumer for ``processing_jobs`` (V1.2, AT-019).

One consumer runs inside the API process by default (``JOBS_CONSUMER=true``), so
V0's contract holds: ``POST /process`` returns at once and the dashboard polls
``document_versions.ingest_status``. The same class drains out of process from
``python -m backend.worker``, which is how a deploy runs jobs off the HTTP path.

The loop is deliberately single-threaded per process. Concurrency is a property
of the queue (conditional claims), not of this object: start a second worker and
it will lease different rows, never the same one.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from time import monotonic

from backend.app.agent.execution import interrupt_investigation, run_agent_investigation
from backend.app.ingestion.execution import MISSING, process_version
from backend.app.ingestion.pipeline import TERMINAL_STATUSES
from backend.app.jobs import AGENT, claim_next, complete_job, fail_job, recover_expired
from backend.app.models import DocumentVersion

logger = logging.getLogger(__name__)

RECOVERY_INTERVAL_SECONDS = 30.0


class JobConsumer:
    """Claim jobs from the durable queue and run them, one at a time."""

    def __init__(
        self,
        app,
        *,
        poll_seconds: float = 0.1,
        lease_seconds: int = 1800,
        owner: str | None = None,
    ) -> None:
        # The retry budget lives on the job row (set at enqueue time), not here:
        # two consumers sharing a queue must agree on how many attempts a job
        # has left.
        self.app = app
        self.poll_seconds = poll_seconds
        self.lease_seconds = lease_seconds
        self.owner = owner or f"consumer:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_recovery = 0.0

    # -- one pass ---------------------------------------------------------
    def run_once(self, limit: int = 1) -> int:
        """Claim and run up to ``limit`` jobs; returns how many were processed."""
        processed = 0
        for _ in range(limit):
            with self.app.state.session_factory() as session:
                job = claim_next(
                    session, owner=self.owner, lease_seconds=self.lease_seconds
                )
            if job is None:
                break
            self._execute(job)
            processed += 1
        return processed

    def recover(self) -> tuple[int, int]:
        """Reclaim jobs whose worker disappeared mid-run."""
        with self.app.state.session_factory() as session:
            requeued, failed = recover_expired(session)
        if requeued or failed:
            logger.warning(
                "recovered expired jobs: requeued=%s failed=%s", requeued, failed
            )
        self._last_recovery = monotonic()
        return requeued, failed

    # -- execution --------------------------------------------------------
    def _execute(self, job) -> None:
        if job.kind == AGENT:
            self._execute_agent(job)
            return
        self._execute_ingest(job)

    def _execute_agent(self, job) -> None:
        """One investigation attempt, with its run kept even when it dies."""
        try:
            run_agent_investigation(self.app, job.target_id)
        except Exception as exc:  # noqa: BLE001 - an attempt must not kill the loop
            logger.warning("agent job %s attempt failed: %s", job.id, exc)
            error = f"investigation error: {exc}"
            with self.app.state.session_factory() as session:
                interrupt_investigation(session, job.target_id, error)
                fail_job(session, job.id, error, owner=self.owner)
            return
        with self.app.state.session_factory() as session:
            complete_job(session, job.id, owner=self.owner)

    def _execute_ingest(self, job) -> None:
        try:
            status = process_version(self.app, job.target_id)
        except Exception as exc:  # noqa: BLE001 - an attempt must not kill the loop
            logger.warning("job %s attempt failed: %s", job.id, exc)
            error = f"ingestion error: {exc}"
            with self.app.state.session_factory() as session:
                finished = fail_job(session, job.id, error, owner=self.owner)
            if finished:
                self._mark_version_failed(job.target_id, error)
            return

        if status == MISSING:
            with self.app.state.session_factory() as session:
                fail_job(
                    session,
                    job.id,
                    "document version not found",
                    permanent=True,
                    owner=self.owner,
                )
            return

        if status not in TERMINAL_STATUSES:
            error = f"ingestion did not reach a terminal state ({status})"
            with self.app.state.session_factory() as session:
                finished = fail_job(session, job.id, error, owner=self.owner)
            if finished:
                self._mark_version_failed(job.target_id, error)
            return

        with self.app.state.session_factory() as session:
            complete_job(session, job.id, owner=self.owner)

    def _mark_version_failed(self, version_id: int, error: str) -> None:
        """A job that is finally failed must not leave its version looking busy."""
        with self.app.state.session_factory() as session:
            version = session.get(DocumentVersion, version_id)
            if version is not None and version.ingest_status not in TERMINAL_STATUSES:
                version.ingest_status = "failed"
                version.ingest_error = error
                session.commit()

    # -- modes ------------------------------------------------------------
    def drain(self) -> int:
        """Run until the queue is empty; returns the number of jobs processed."""
        self.recover()
        total = 0
        while True:
            processed = self.run_once(limit=1)
            if processed == 0:
                return total
            total += processed

    def run_forever(self) -> None:
        """Poll the queue until stopped. Used by ``backend.worker``."""
        self.recover()
        try:
            while not self._stop.is_set():
                if self.run_once(limit=1) == 0:
                    if monotonic() - self._last_recovery >= RECOVERY_INTERVAL_SECONDS:
                        self.recover()
                    self._stop.wait(self.poll_seconds)
        except KeyboardInterrupt:  # pragma: no cover - operator interrupt
            return

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._loop, name="processing-jobs", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        self.recover()
        while not self._stop.is_set():
            try:
                processed = self.run_once(limit=1)
            except Exception:
                logger.exception("job consumer loop error")
                processed = 0
            if processed == 0:
                if monotonic() - self._last_recovery >= RECOVERY_INTERVAL_SECONDS:
                    self.recover()
                self._stop.wait(self.poll_seconds)
