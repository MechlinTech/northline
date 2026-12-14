from unittest.mock import MagicMock, patch

import pytest

from app.core.config import settings
from app.core.database import DatabasePool, _build_database_url


def test_database_pool_startup_initializes_pool():
    with patch("app.core.database.ConnectionPool") as mock_pool_cls:
        instance = mock_pool_cls.return_value
        db_pool = DatabasePool()
        db_pool.startup()
        assert db_pool._pool is instance
        mock_pool_cls.assert_called_once()


def test_database_pool_health_check_success():
    db_pool = DatabasePool()

    mock_conn = MagicMock()
    cursor = MagicMock()
    mock_conn.cursor.return_value.__enter__.return_value = cursor
    mock_conn.cursor.return_value.__exit__.return_value = False

    cursor.fetchone.return_value = [(1,)]
    cursor.execute.return_value = None

    # Simulate the sequence: SELECT 1, then pg_extension query
    # First fetchone after SELECT 1 returns [(1,)]
    # Second fetchone after pg_extension query returns ("vector",)
    cursor.fetchone.side_effect = [(1,), ("vector",)]

    db_pool._pool = MagicMock()
    db_pool._pool.connection.return_value.__enter__.return_value = mock_conn

    result = db_pool.health_check()
    assert result["status"] == "healthy"
    assert result["service"] == "jobmate-ai-db"
    assert result["pgvector"] is True


def test_database_pool_health_check_unhealthy_on_error():
    db_pool = DatabasePool()
    db_pool._pool = MagicMock()
    db_pool._pool.connection.side_effect = Exception("connection failed")

    result = db_pool.health_check()
    assert result["status"] == "unhealthy"


def test_database_pool_shutdown_closes_pool():
    db_pool = DatabasePool()
    mock_pool = MagicMock()
    db_pool._pool = mock_pool
    db_pool.shutdown()
    mock_pool.close.assert_called_once()
    assert db_pool._pool is None


def test_database_pool_health_check_without_pool():
    db_pool = DatabasePool()
    result = db_pool.health_check()
    assert result["status"] == "unhealthy"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postgresql+psycopg://u:p@h:6543/db", "postgresql://u:p@h:6543/db"),
        ("postgres://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
        ("postgresql://u:p@h:5432/db", "postgresql://u:p@h:5432/db"),
    ],
)
def test_database_url_from_env_is_normalized(monkeypatch, raw, expected):
    """Deployment templates use SQLAlchemy-style URLs; psycopg needs plain."""
    monkeypatch.setenv("DATABASE_URL", raw)

    assert _build_database_url() == expected


def test_database_url_falls_back_to_settings(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@h/db")

    assert _build_database_url() == "postgresql://u:p@h/db"
