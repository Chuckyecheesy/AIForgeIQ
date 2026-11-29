"""Durable processing-job queue (V1.2, AT-019).

A ``processing_jobs`` row is the unit of background work. The HTTP layer only
writes rows (:func:`enqueue_job`); a consumer claims one with a conditional
update and a lease (:func:`claim_job` / :func:`claim_next`), runs it, then
records the outcome (:func:`complete_job` / :func:`fail_job`).
:func:`recover_expired` puts work whose worker died back on the queue, so a
restart loses no run.

Kinds: ``ingest`` (one document version) and ``agent`` (one change-event
investigation). Both use the same lease, retry and idempotency rules; the work
itself lives in ``backend.app.ingestion.execution`` and
``backend.app.agent.execution``.

The rules this module enforces (``specs/database-schema.md``, D-057/D-058):

- one row per ``idempotency_key`` — enqueueing the same target twice returns the
  same row, so a retried request cannot start a second run;
- a claim is ``UPDATE ... WHERE id = :id AND state = 'queued'``, so two workers
  cannot both win the same job;
- an attempt is counted at claim time, so a worker that dies mid-run still
  spends one; a job that exhausts ``max_attempts`` ends ``failed`` instead of
  looping forever;
- a lease owner's result is only recorded while it still holds the lease.

Nothing here approves, verifies or publishes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.models import ProcessingJob

INGEST = "ingest"
AGENT = "agent"

QUEUED = "queued"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"

UNFINISHED_STATES = (QUEUED, RUNNING)
FINISHED_STATES = (SUCCEEDED, FAILED)


def utcnow() -> datetime:
    """Naive UTC, matching the ``CURRENT_TIMESTAMP`` the columns default to."""
    return datetime.now(UTC).replace(tzinfo=None)


def ingest_key(version_id: int) -> str:
    """The idempotency key for ingesting one document version.

    One key per version for the life of the database: a replayed upload or a
    repeated ``POST /process`` resolves to the same job row.
    """
    return f"ingest:version:{version_id}"


def agent_key(change_event_id: int) -> str:
    """The idempotency key for investigating one change event.

    One investigation row per event: a repeated ``/investigate`` returns the same
    job, and a retry after a crash runs that row rather than opening a second one.
    """
    return f"agent:change-event:{change_event_id}"


def enqueue_job(
    session: Session,
    *,
    kind: str,
    target_id: int,
    key: str,
    max_attempts: int = 3,
) -> tuple[ProcessingJob, bool]:
    """Queue work for ``target_id``; returns ``(job, should_run)``.

    ``should_run`` is true for a new row and for a previously failed job that is
    being retried, so the caller can tell "already queued" from "work is ready".
    An explicit re-enqueue of a failed job resets its attempts: a human asking
    again is a new intent, not a replay.
    """
    existing = session.scalar(
        select(ProcessingJob).where(ProcessingJob.idempotency_key == key)
    )
    if existing is not None:
        if existing.state != FAILED:
            return existing, False
        existing.state = QUEUED
        existing.attempts = 0
        existing.max_attempts = max_attempts
        existing.lease_owner = None
        existing.lease_expires_at = None
        existing.started_at = None
        existing.finished_at = None
        session.commit()
        return existing, True

    job = ProcessingJob(
        kind=kind,
        target_id=target_id,
        idempotency_key=key,
        state=QUEUED,
        attempts=0,
        max_attempts=max_attempts,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError:
        # Another worker enqueued the same target between the select and the
        # insert; the unique key is the arbiter, and its row is the one to use.
        session.rollback()
        existing = session.scalar(
            select(ProcessingJob).where(ProcessingJob.idempotency_key == key)
        )
        if existing is None:  # pragma: no cover - requires a third writer
            raise
        return existing, False
    return job, True


def enqueue_ingest(
    session: Session, version_id: int, *, max_attempts: int = 3
) -> tuple[ProcessingJob, bool]:
    """Queue ingestion for one document version."""
    return enqueue_job(
        session,
        kind=INGEST,
        target_id=version_id,
        key=ingest_key(version_id),
        max_attempts=max_attempts,
    )


def enqueue_agent(
    session: Session, change_event_id: int, *, max_attempts: int = 3
) -> tuple[ProcessingJob, bool]:
    """Queue the investigation of one change event."""
    return enqueue_job(
        session,
        kind=AGENT,
        target_id=change_event_id,
        key=agent_key(change_event_id),
        max_attempts=max_attempts,
    )


def claim_agent_job(
    session: Session,
    change_event_id: int,
    *,
    owner: str,
    lease_seconds: int,
    max_attempts: int = 3,
    now: datetime | None = None,
) -> ProcessingJob | None:
    """Queue **and** lease one event's investigation in a single commit.

    ``/investigate`` runs the job it queues, in-request, so the row must never be
    observable in ``queued`` state: the in-process consumer also runs ``agent``
    jobs and polls every ``jobs_poll_seconds``, so between an enqueue commit and
    a separate claim commit it can take the job — and the request then answers
    ``409`` for an investigation that is running perfectly well under another
    owner. Writing the row already leased removes the window entirely; a
    consumer can then only ever find an *abandoned* job, which is what its lease
    recovery is for.

    ``None`` means there is nothing to run: an attempt is already running (the
    genuine concurrent-request case, reported as ``409``), or the event already
    has a report, so re-investigating it is refused. A job left ``queued`` by a
    retry or by ``recover_expired`` is leased rather than ignored — that work is
    waiting for an owner, and the request is a valid one.
    """
    now = now or utcnow()
    lease_expires_at = now + timedelta(seconds=lease_seconds)
    key = agent_key(change_event_id)

    def _lease(job: ProcessingJob, attempts: int) -> ProcessingJob:
        job.state = RUNNING
        job.attempts = attempts
        job.max_attempts = max_attempts
        job.lease_owner = owner
        job.lease_expires_at = lease_expires_at
        job.started_at = now
        job.finished_at = None
        job.last_error = None
        session.commit()
        return job

    existing = session.scalar(
        select(ProcessingJob).where(ProcessingJob.idempotency_key == key)
    )
    if existing is not None:
        if existing.state == RUNNING:
            return None
        if existing.state == QUEUED:
            # Retry pending or recovered after a dead worker: claim it now.
            return _lease(existing, existing.attempts + 1)
        if existing.state == FAILED:
            # A human asking again is new intent, not a replay.
            return _lease(existing, 1)
        # SUCCEEDED: the event already has a report; do not start a second run.
        return None

    job = ProcessingJob(
        kind=AGENT,
        target_id=change_event_id,
        idempotency_key=key,
        state=RUNNING,
        attempts=1,
        max_attempts=max_attempts,
        lease_owner=owner,
        lease_expires_at=lease_expires_at,
        started_at=now,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError:
        # A concurrent request inserted the same key first; it owns the run.
        session.rollback()
        return None
    return job


def claim_job(
    session: Session,
    job_id: int,
    *,
    owner: str,
    lease_seconds: int,
    now: datetime | None = None,
) -> ProcessingJob | None:
    """Lease one specific job to ``owner``, or return ``None`` if it was taken.

    Used by the synchronous ``/investigate`` path, which runs the job it just
    queued in-request and must not race the consumer for it.
    """
    now = now or utcnow()
    result = session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job_id, ProcessingJob.state == QUEUED)
        .values(
            state=RUNNING,
            lease_owner=owner,
            lease_expires_at=now + timedelta(seconds=lease_seconds),
            attempts=ProcessingJob.attempts + 1,
            started_at=func.coalesce(ProcessingJob.started_at, func.now()),
        )
    )
    session.commit()
    if result.rowcount != 1:
        return None
    # populate_existing: the UPDATE changed columns the identity map may still
    # hold stale (unset) values for, and the caller acts on exactly those.
    return session.get(ProcessingJob, job_id, populate_existing=True)


def claim_next(
    session: Session,
    *,
    owner: str,
    lease_seconds: int,
    now: datetime | None = None,
) -> ProcessingJob | None:
    """Lease the oldest runnable job to ``owner``, or return ``None``.

    The claim is conditional on the row still being ``queued``, so a lost race
    returns ``None`` rather than stealing work. ``attempts`` is incremented here
    because an attempt that kills its worker still counts against the budget.
    """
    candidate_id = session.scalar(
        select(ProcessingJob.id)
        .where(
            ProcessingJob.state == QUEUED,
            ProcessingJob.attempts < ProcessingJob.max_attempts,
        )
        .order_by(ProcessingJob.id)
        .limit(1)
    )
    if candidate_id is None:
        return None
    return claim_job(
        session, candidate_id, owner=owner, lease_seconds=lease_seconds, now=now
    )


def complete_job(session: Session, job_id: int, *, owner: str | None = None) -> bool:
    """Record success. With ``owner``, the write is refused unless the lease holds."""
    conditions = [ProcessingJob.id == job_id, ProcessingJob.state == RUNNING]
    if owner is not None:
        conditions.append(ProcessingJob.lease_owner == owner)
    result = session.execute(
        update(ProcessingJob)
        .where(*conditions)
        .values(
            state=SUCCEEDED,
            finished_at=utcnow(),
            lease_owner=None,
            lease_expires_at=None,
            last_error=None,
        )
    )
    session.commit()
    return result.rowcount == 1


def fail_job(
    session: Session,
    job_id: int,
    error: str,
    *,
    permanent: bool = False,
    owner: str | None = None,
) -> bool:
    """Record a failed attempt; returns True when the job is now finished.

    A retryable failure goes back to ``queued`` with the error attached; the
    attempt already counted at claim time bounds the loop. ``permanent`` or an
    exhausted budget ends the job as ``failed``.
    """
    job = session.get(ProcessingJob, job_id)
    if job is None:
        return True
    if owner is not None and job.lease_owner not in (None, owner):
        return False
    job.last_error = (error or "")[:2000]
    job.lease_owner = None
    job.lease_expires_at = None
    if permanent or job.attempts >= job.max_attempts:
        job.state = FAILED
        job.finished_at = utcnow()
        finished = True
    else:
        job.state = QUEUED
        finished = False
    session.commit()
    return finished


def recover_expired(session: Session, *, now: datetime | None = None) -> tuple[int, int]:
    """Return jobs whose lease expired to the queue; returns ``(requeued, failed)``.

    A job whose budget is already spent ends ``failed`` rather than being
    requeued, so a job that kills its worker every time cannot spin forever.
    """
    now = now or utcnow()
    expired = session.scalars(
        select(ProcessingJob).where(
            ProcessingJob.state == RUNNING,
            ProcessingJob.lease_expires_at.is_not(None),
            ProcessingJob.lease_expires_at < now,
        )
    ).all()
    requeued = failed = 0
    for job in expired:
        job.lease_owner = None
        job.lease_expires_at = None
        if job.attempts >= job.max_attempts:
            job.state = FAILED
            job.finished_at = now
            job.last_error = job.last_error or "lease expired; attempts exhausted"
            failed += 1
        else:
            job.state = QUEUED
            job.last_error = job.last_error or "lease expired"
            requeued += 1
    session.commit()
    return requeued, failed
