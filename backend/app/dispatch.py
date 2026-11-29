"""Asynchronous dispatch to the ingest Lambda (V1.0, D-087).

``POST /api/products/{id}/process`` writes the durable job rows itself, so the
work cannot be lost whatever happens next. What it cannot do on Lambda is run
them: the API function holds no polling consumer (``jobs_consumer=False``). This
module closes that gap by invoking the ingest function asynchronously — the
queue entry is already committed, so the invocation is a nudge, not the record.

Local development, ``scripts/demo.sh`` and the whole test suite have no function
to invoke and no AWS client: with ``INGEST_FUNCTION_NAME`` unset the call is a
no-op that reports ``in_app``, and the in-process consumer (or
``backend.app.worker``) drains the queue exactly as in V1.2.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)

IN_APP = "in_app"
INVOKED = "invoked"
FAILED = "failed"


def dispatch_ingest(settings) -> str:
    """Ask the ingest function to drain the queue. Never raises.

    A dispatch failure must not fail the operator's request: the job rows are
    durable and a retry is one button press. The returned status is reported to
    the caller so "queued but not nudged" is visible rather than silent.
    """
    name = getattr(settings, "ingest_function_name", None)
    if not name:
        return IN_APP
    try:
        import boto3

        boto3.client("lambda", region_name=getattr(settings, "s3_region", None)).invoke(
            FunctionName=name,
            InvocationType="Event",
            Payload=json.dumps({"source": "api", "action": "drain"}).encode("utf-8"),
        )
    except Exception as exc:  # noqa: BLE001 - a nudge must never fail the request
        logger.warning("ingest dispatch failed: %s", exc)
        return FAILED
    return INVOKED
