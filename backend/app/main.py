from contextlib import asynccontextmanager

import helpers.date_helper
import helpers.file_helper
import helpers.string_helper
import helpers.validation_helper

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import api_router
from app.core.config import settings
from app.core.database import db_pool
from app.core.exceptions import add_exception_handlers


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler.

    Startup:
        - Initialize the PostgreSQL connection pool
        - Ensure pgvector extension is available

    Shutdown:
        - Close all pooled connections

    Resume parsing recovery is handled by the Celery beat schedule
    (``app.workers.tasks.resumes.recover_resume_parsing_jobs``), not by the API
    process.
    """
    # Startup
    db_pool.startup()

    try:
        yield
    finally:
        # Shutdown
        db_pool.shutdown()


app = FastAPI(
    title=settings.app_name,
    description="AI-powered job search and application assistant",
    version=settings.app_version,
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

add_exception_handlers(app)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health/db", tags=["Health"])
async def database_health():
    """Database health check endpoint.

    Executes ``SELECT 1`` against the connection pool.
    Does not expose any credentials.
    """
    return db_pool.health_check()
