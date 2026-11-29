"""AWS Lambda entry points (V1.0, D-084/D-085).

Two functions, one module, two different invocation shapes:

- ``api_handler`` — Mangum wrapping the FastAPI app, behind a **Function URL**.
- ``ingest_handler`` — an S3 ``ObjectCreated`` notification: resolve the uploaded
  object key to its document version, enqueue it, and drain the durable queue.

Both boot the application **once per container at import time**, not once per
invocation. ``create_app``'s lifespan does real work — the schema check, the
BM25 rebuild from Postgres, the per-tenant indexes — and Mangum's per-request
lifespan handling would pay for all of it on every request. The same reason
``backend.app.worker`` enters the lifespan explicitly (V1.2).

The in-process queue consumer is off in both functions: a Lambda must not own a
polling thread, and ingestion runs when the ingest function is invoked. Nothing
here approves, verifies or publishes — those stay human actions (policy 7).
"""

from __future__ import annotations

import asyncio
import logging
from urllib.parse import unquote_plus

from backend.app.config import Settings
from backend.app.ingestion.consumer import JobConsumer
from backend.app.jobs import enqueue_ingest
from backend.app.main import create_app
from backend.app.models import DocumentVersion
from mangum import Mangum
from sqlalchemy import select

logger = logging.getLogger(__name__)


def _boot_app():
    """Build the app and enter its lifespan once for the container's lifetime."""
    settings = Settings(jobs_consumer=False)
    app = create_app(settings)
    context = app.router.lifespan_context(app)
    # The container dies with the process, so the lifespan is never exited: the
    # engine and indexes live as long as the execution environment does.
    asyncio.run(context.__aenter__())
    return app


app = _boot_app()

# lifespan="off" because _boot_app ran it: Mangum must not run it again.
api_handler = Mangum(app, lifespan="off")


def _object_keys(event) -> list[str]:
    """The object keys in an S3 notification, with S3's URL encoding undone.

    S3 replaces a space with ``+`` and escapes other characters in
    ``s3.object.key``, so the recorded key is not the stored key until it is
    decoded — a filename with a space would otherwise never match its row.
    """
    keys: list[str] = []
    for record in (event or {}).get("Records", []):
        key = (((record or {}).get("s3") or {}).get("object") or {}).get("key")
        if key:
            keys.append(unquote_plus(str(key)))
    return keys


def ingest_handler(event, context=None):
    """Handle an S3 ``ObjectCreated`` notification and drain the job queue.

    The notification is a **hint**, not the work item: the authoritative row is
    the ``document_versions`` row the completed upload wrote, and the
    authoritative queue is ``processing_jobs``. Consequences:

    - a key with no row is logged and dropped. S3 can deliver the notification
      before the upload request's transaction commits, and a redelivery finds
      the row once it has;
    - a redelivered event cannot start a second run. ``enqueue_ingest`` is keyed
      ``ingest:version:<id>``, so the same version resolves to the same job row
      (AT-019);
    - draining is bounded by whatever is queued, so a batch notification and a
      retried one cost the same.
    """
    keys = _object_keys(event)
    queued: list[int] = []
    with app.state.session_factory() as session:
        for key in keys:
            version_id = session.scalar(
                select(DocumentVersion.id).where(DocumentVersion.storage_key == key)
            )
            if version_id is None:
                logger.warning("s3 notification for an unknown object key: %s", key)
                continue
            enqueue_ingest(
                session,
                int(version_id),
                max_attempts=app.state.settings.jobs_max_attempts,
            )
            queued.append(int(version_id))

    if not queued:
        return {"queued": [], "processed": 0}

    settings = app.state.settings
    consumer = JobConsumer(
        app,
        poll_seconds=settings.jobs_poll_seconds,
        lease_seconds=settings.jobs_lease_seconds,
    )
    processed = consumer.drain()
    logger.info("ingest invocation queued=%s processed=%s", queued, processed)
    return {"queued": queued, "processed": processed}
