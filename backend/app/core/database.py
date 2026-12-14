import os
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg_pool import ConnectionPool

from app.core.config import settings


def _build_database_url() -> str:
    """Build the PostgreSQL connection string from configuration.

    Precedence:
        1. ``DATABASE_URL`` environment variable (explicit, e.g. the compose
           ``db`` service or a managed pooler).
        2. ``settings.database_url`` fallback (local development).

    The result is only used internally and is never logged or returned.
    """
    database_url = os.environ.get("DATABASE_URL") or settings.database_url
    for prefix in ("postgresql+psycopg://", "postgres://"):
        if database_url.startswith(prefix):
            return "postgresql://" + database_url[len(prefix) :]
    return database_url


class DatabasePool:
    """Managed lifecycle for a psycopg connection pool.

    Provides startup and shutdown hooks suitable for FastAPI lifespan management,
    plus a :meth:`health_check` that runs ``SELECT 1`` without exposing credentials.
    """

    def __init__(self) -> None:
        self._pool: ConnectionPool | None = None

    @property
    def pool(self) -> ConnectionPool:
        """Return the active connection pool, raising if not started."""
        if self._pool is None:
            raise RuntimeError("Database pool not initialized. Call startup() first.")
        return self._pool

    def startup(self) -> None:
        """Create the connection pool and ensure pgvector extension exists."""
        database_url = _build_database_url()
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=settings.database_pool_size,
            max_waiting=settings.database_max_overflow,
            kwargs={"autocommit": True},
        )
        # Ensure pgvector extension is available for AI embedding columns
        with self._pool.connection() as conn, conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")

    def shutdown(self) -> None:
        """Close all pool connections."""
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def health_check(self) -> dict:
        """Run ``SELECT 1`` against the pool without exposing credentials.

        Returns:
            dict: ``{"status": "healthy"|"unhealthy", "service": "jobmate-ai-db", ...}``
        """
        try:
            with self.pool.connection() as conn, conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
                cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector'")
                row = cur.fetchone()
                vector_available = row[0] == "vector" if row else False
            return {
                "status": "healthy",
                "service": "jobmate-ai-db",
                "pgvector": vector_available,
            }
        except Exception as e:
            return {"status": "unhealthy", "service": "jobmate-ai-db", "error": str(e)}


# Module-level singleton used by lifespan handlers and routes
db_pool = DatabasePool()


@contextmanager
def get_db_connection() -> Iterator[psycopg.Connection]:
    """Context manager yielding a connection from the pool.

    Raises ``RuntimeError`` if the pool has not been started through a Celery
    worker lifecycle signal (``worker_init`` / ``worker_shutdown``); otherwise
    yields connections from ``db_pool.pool.connection()``.
    """
    if db_pool._pool is None:
        raise RuntimeError(
            "Database pool not initialized. Call db_pool.startup() (triggered by "
            "the 'worker_init' Celery signal) before starting workers."
        )
    with db_pool.pool.connection() as conn:
        yield conn
