"""Out-of-process durable-job worker (V1.2, AT-019).

    uv run --project backend python -m backend.app.worker --once   # drain, exit
    uv run --project backend python -m backend.app.worker          # poll

The worker builds the same application the API does (same ``DATABASE_PATH``,
``UPLOAD_DIR`` and providers) but with the in-process consumer switched off, so
exactly one process owns the queue. ``--once`` is the deploy/cron shape: drain
whatever is queued and exit, leaving the return code to the job runner.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from backend.app.config import Settings
from backend.app.ingestion.consumer import JobConsumer
from backend.app.main import create_app


async def _run(app, *, once: bool) -> int:
    async with app.router.lifespan_context(app):
        settings = app.state.settings
        consumer = JobConsumer(
            app,
            poll_seconds=settings.jobs_poll_seconds,
            lease_seconds=settings.jobs_lease_seconds,
        )
        if once:
            processed = consumer.drain()
            # The count is output, not status: a job runner reads the exit code,
            # and draining three jobs successfully is still success (0).
            print(f"processed {processed} job(s)", flush=True)
            return 0
        consumer.run_forever()
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.app.worker",
        description="Drain durable processing jobs for AIForgeIQ.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="process everything that is queued, then exit",
    )
    args = parser.parse_args(argv)
    # The worker is the consumer here; running the in-app one as well would put
    # two consumers on one queue for no benefit.
    settings = Settings(jobs_consumer=False)
    app = create_app(settings)
    return asyncio.run(_run(app, once=args.once))


if __name__ == "__main__":  # pragma: no cover - exercised as a module
    sys.exit(main())
