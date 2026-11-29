from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.app import tenancy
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
from backend.app.models import Evidence
from backend.app.providers import get_judge, get_llm_provider
from backend.app.research import (
    WebResearchService,
    get_web_research_provider,
    selectable_backends,
)
from backend.app.retrieval.indexing import BM25Index, build_vector_index
from backend.app.review import ReviewError
from backend.app.storage import build_storage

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


REQUIRED_TABLES = {"documents", "document_versions", "claims", "processing_jobs"}


def _require_schema(engine) -> None:
    """Fail fast when the database has not been migrated (D-059).

    Startup checks the schema; it does not build it. A developer or container
    database that skipped ``alembic upgrade head`` gets one clear error here
    instead of a half-working request path that fails later on a missing column.
    """
    present = set(inspect(engine).get_table_names())
    missing = sorted(REQUIRED_TABLES - present)
    if missing:
        raise RuntimeError(
            "database schema is not migrated (missing: "
            + ", ".join(missing)
            + "); run `cd backend && uv run alembic upgrade head` first"
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    engine = app.state.engine
    # The schema is Alembic's (D-056/D-059): startup checks it and never creates
    # or alters it. Migrations run in the deploy step, where one runner and a
    # rollback story exist; a Lambda cold start must not race another on DDL.
    _require_schema(engine)
    # The backend decides what "prepared" means: create UPLOAD_DIR, or nothing
    # for a bucket the deployment already provisioned (D-085).
    app.state.storage.prepare()

    bm25_index = BM25Index()
    # Chroma where there is a durable disk; nothing on a platform whose /tmp dies
    # with the container (VECTOR_INDEX=off, D-088). Either way the object answers
    # the same surface, so no read path branches on which one it got.
    vector_index = build_vector_index(
        settings.vector_index, settings.chroma_persist_dir
    )
    tenant_indexes: dict[int, BM25Index] = {}
    db = app.state.session_factory()
    try:
        bm25_index = _rebuild_bm25(db)
        # One index per manufacturer: a scoped query never ranks another
        # tenant's corpus (V1.1a, D-061). The demo (unscoped) principal keeps
        # the single global index V0 had.
        tenant_units = tenancy.units_by_tenant(db)
        tenant_indexes = tenancy.rebuild_tenant_indexes(db, units=tenant_units)
        # The vector leg is one collection per tenant (D-077); a fresh process
        # must not serve a scoped query against an empty collection.
        tenancy.prime_tenant_vectors(vector_index, tenant_units)
    finally:
        db.close()

    app.state.bm25_index = bm25_index
    app.state.bm25_by_tenant = tenant_indexes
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
        # Chroma keeps its system in a process-wide cache keyed by path and stops
        # it only when the last client closes. Without this line a process that
        # boots the app many times (the suite) exhausts threads.
        app.state.vector_index.close()
        closer = getattr(app.state.web_research_provider, "close", None)
        if callable(closer):
            closer()
        engine.dispose()


def _build_sha() -> str:
    """The commit a Lambda package was built from, or ``"local"`` off a package.

    ``scripts/build_lambda_packages.sh`` writes ``aiforgeiq_build.py`` at the zip
    root, so a deployed function reports exactly which build is answering. That
    is what lets a deploy fail when the edge is still serving the previous build
    instead of going green on ``/api/health`` alone.
    """
    try:
        from aiforgeiq_build import BUILD_SHA  # baked into the Lambda package
    except ImportError:
        return "local"
    return str(BUILD_SHA)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_path, database_url=settings.database_url)
    session_factory = make_session_factory(engine)

    # A configured identity provider means a real deployment: falling back to
    # the demo principal there would serve one seeded tenant to anyone. The
    # local default stays demo because SUPABASE_URL is unset (D-077).
    if settings.supabase_url and settings.tenancy_mode != "enforced":
        raise RuntimeError(
            "TENANCY_MODE=enforced is required when SUPABASE_URL is set: "
            "a configured provider must not fall back to the demo principal"
        )

    # The mirror of the check above. Enforced mode with no provider cannot
    # resolve anyone, so every operator route would answer 401 while
    # /api/health stayed green — a deployment that looks healthy and cannot
    # sign anyone in (observed on the live function, 2026-11-29). Refusing to
    # boot turns that into a failed smoke test instead.
    if settings.tenancy_mode == "enforced" and not settings.supabase_url:
        raise RuntimeError(
            "SUPABASE_URL is required when TENANCY_MODE=enforced: without a "
            "provider every operator route answers 401 while health stays green"
        )

    app = FastAPI(title="AIForgeIQ API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    # V1.1b: an identity provider is configured only when SUPABASE_URL is set.
    # Without it the app keeps V0's demo principal, so local runs and the whole
    # suite stay network-free and credential-free.
    if settings.supabase_url:
        from backend.app import authn

        app.state.principal_resolver = authn.build_resolver(
            session_factory,
            authn.SupabaseTokenVerifier(
                settings.supabase_url, audience=settings.supabase_jwt_audience
            ),
        )
    app.state.upload_dir = settings.upload_dir
    # Document bytes go through one boundary: S3_BUCKET set → S3, unset → the
    # UPLOAD_DIR tree V0 used (D-085).
    app.state.storage = build_storage(settings)
    app.state.llm_provider = get_llm_provider(settings)
    app.state.judge = get_judge()
    # Web research stays off unless WEB_RESEARCH_PROFILE=webrouter: under the
    # default the factory returns the no-network stand-in (D-027).
    web_research_provider = get_web_research_provider(settings)
    app.state.web_research_provider = web_research_provider
    app.state.web_research = WebResearchService(
        web_research_provider,
        storage=app.state.storage,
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

    @app.exception_handler(ReviewError)
    def _review_error(request, exc: ReviewError):
        """A tenancy or role refusal raised outside a route's own handler.

        Routes that map ReviewError themselves are unchanged; without this an
        uncaught 401/403/404 would surface as a 500.
        """
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    @app.get("/api/health")
    def health():
        # Read by the deploy gate (`.github/workflows/deploy.yml`): which build
        # is answering, and whether identity is configured. A green health with
        # provider="demo" is a site nobody can sign in to.
        return {
            "status": "ok",
            "build": _build_sha(),
            "auth": {
                "tenancy": settings.tenancy_mode,
                "provider": "configured" if settings.supabase_url else "demo",
            },
        }

    return app


app = create_app()
