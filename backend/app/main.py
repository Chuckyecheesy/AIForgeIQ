from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes.documents import router as documents_router
from backend.app.config import Settings
from backend.app.db import make_engine, make_session_factory
from backend.app.models import Base


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_path)
    session_factory = make_session_factory(engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        Base.metadata.create_all(bind=engine)
        os.makedirs(settings.upload_dir, exist_ok=True)
        yield
        engine.dispose()

    app = FastAPI(title="AIForgeIQ API", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.upload_dir = settings.upload_dir

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.public_base_url],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(documents_router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    return app


app = create_app()
