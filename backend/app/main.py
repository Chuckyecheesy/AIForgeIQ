from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from backend.app.api.routes.ask import router as ask_router
from backend.app.api.routes.calculations import router as calculations_router
from backend.app.api.routes.change_events import router as change_events_router
from backend.app.api.routes.claims import router as claims_router
from backend.app.api.routes.dashboard import router as dashboard_router
from backend.app.api.routes.documents import router as documents_router
from backend.app.api.routes.passport import router as passport_router
from backend.app.api.routes.process import router as process_router
from backend.app.api.routes.reconciliation import router as reconciliation_router
from backend.app.api.routes.research import router as research_router
from backend.app.api.routes.review import router as review_router
from backend.app.api.routes.search import router as search_router
from backend.app.config import Settings
from backend.app.db import make_engine, make_session_factory
from backend.app.ingestion.consumer import JobConsumer
from backend.app.models import Base, Evidence
from backend.app.providers import get_judge, get_llm_provider
from backend.app.research import (
    WebResearchService,
    get_web_research_provider,
    selectable_backends,
)
from backend.app.retrieval.indexing import BM25Index, VectorIndex

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def cors_origins(public_base_url: str) -> list[str]:
    """Allowed browser origins for the operator dashboard.

    ``PUBLIC_BASE_URL`` names one spelling of the local dashboard, but
    ``localhost`` and ``127.0.0.1`` are different origins to a browser: opening
    the panel on the other spelling used to fail its preflight and render
    "Failed to fetch". Loopback spellings are therefore aliased; any other host
    is allowed exactly as configured and nothing wider.
    """
    base = (public_base_url or "").rstrip("/")
    origins = {base} if base else set()
    parsed = urlparse(base)
    if (parsed.hostname or "").lower() in LOOPBACK_HOSTS:
        for alias in ("localhost", "127.0.0.1", "[::1]"):
            netloc = f"{alias}:{parsed.port}" if parsed.port else alias
            origins.add(f"{parsed.scheme}://{netloc}")
    return sorted(origins)


def _rebuild_bm25(db: Session) -> BM25Index:
    index = BM25Index()
    rows = db.scalars(select(Evidence)).all()
    units = [
        {
            "id": row.id,
            "text": row.text or "",
            "metadata": {"document_version_id": row.document_version_id},
        }
        for row in rows
    ]
    index.add(units)
    return index


def _ensure_change_event_columns(engine) -> None:
    """Additive migration for databases created before D-048.

    ``create_all`` never alters an existing table, so a local ``data/`` database
    from an earlier run would otherwise be missing the new columns.
    """
    inspector = inspect(engine)
    if "change_events" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("change_events")}
    additions = {
        "kind": "VARCHAR",
        "field_key": "VARCHAR",
        "recency": "JSON",
        "resolution": "JSON",
    }
    with engine.begin() as connection:
        for name, column_type in additions.items():
            if name not in existing:
                connection.execute(
                    text(f"ALTER TABLE change_events ADD COLUMN {name} {column_type}")
                )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    engine = app.state.engine
    # Bootstrap only (D-056): create_all builds the schema for a database that
    # has none; it is not the upgrade path. Existing databases are migrated with
    # `uv run alembic upgrade head` before startup, and migrations never run here
    # (a cold start must not race another cold start on DDL).
    Base.metadata.create_all(bind=engine)
    _ensure_change_event_columns(engine)
    os.makedirs(settings.upload_dir, exist_ok=True)

    bm25_index = BM25Index()
    vector_index = VectorIndex(persist_dir=settings.chroma_persist_dir)
    db = app.state.session_factory()
    try:
        bm25_index = _rebuild_bm25(db)
    finally:
        db.close()

    app.state.bm25_index = bm25_index
    app.state.vector_index = vector_index
    app.state.retrieval_lock = threading.Lock()

    # V1.2: jobs drain from `processing_jobs`, not from a request thread. One
    # consumer per process keeps the POST /process -> poll contract; a deploy
    # that runs `backend.worker` instead sets JOBS_CONSUMER=false so the two do
    # not compete for the same rows (the conditional claim makes it safe either
    # way, just wasteful).
    consumer: JobConsumer | None = None
    if settings.jobs_consumer:
        consumer = JobConsumer(
            app,
            poll_seconds=settings.jobs_poll_seconds,
            lease_seconds=settings.jobs_lease_seconds,
        )
        consumer.start()
    try:
        yield
    finally:
        if consumer is not None:
            consumer.stop()
        closer = getattr(app.state.web_research_provider, "close", None)
        if callable(closer):
            closer()
        engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_path)
    session_factory = make_session_factory(engine)

    app = FastAPI(title="AIForgeIQ API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.upload_dir = settings.upload_dir
    app.state.llm_provider = get_llm_provider(settings)
    app.state.judge = get_judge()
    # Web research stays off unless WEB_RESEARCH_PROFILE=webrouter: under the
    # default the factory returns the no-network stand-in (D-027).
    web_research_provider = get_web_research_provider(settings)
    app.state.web_research_provider = web_research_provider
    app.state.web_research = WebResearchService(
        web_research_provider,
        upload_dir=settings.upload_dir,
        max_results=settings.web_research_max_results,
        timeout=settings.web_research_timeout_seconds,
        chunk_chars=settings.web_research_chunk_chars,
        backends=selectable_backends(settings),
        default_provider=settings.web_research_provider,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(settings.public_base_url),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(documents_router)
    app.include_router(process_router)
    app.include_router(search_router)
    app.include_router(ask_router)
    app.include_router(dashboard_router)
    app.include_router(research_router)
    app.include_router(claims_router)
    app.include_router(review_router)
    app.include_router(passport_router)
    app.include_router(change_events_router)
    app.include_router(calculations_router)
    app.include_router(reconciliation_router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
