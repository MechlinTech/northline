from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "JobMate AI"
    app_version: str = "0.1.0"
    debug: bool = False

    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/jobmate_ai"
    database_pool_size: int = 10
    database_max_overflow: int = 20

    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    # Groq AI configuration (centralized AI module)
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_timeout_seconds: float = 30.0
    groq_max_retries: int = 2
    groq_retry_backoff_seconds: float = 1.0

    # Celery / Redis configuration. The connection URL is supplied through the
    # environment so credentials are never committed to source control.
    redis_url: str | None = None

    # Job discovery limits: conservative per-provider caps per run. Total
    # provider API calls per run <= providers * discovery_max_queries *
    # discovery_max_pages. discovery_max_attempts is the run-level attempt
    # budget and must stay <= the discovery task's Celery max_retries.
    discovery_max_queries: int = 4
    discovery_max_pages: int = 3
    discovery_max_jobs_per_provider: int = 60
    discovery_max_attempts: int = 3
    matching_batch_size: int = 20

    cors_origins: list[str] = ["http://localhost:3000"]

    # Supabase configuration. Pydantic-settings validates aliases first, so the
    # variable names here are the ones actually read from the environment.
    supabase_url: str | None = Field(default=None, validation_alias="SUPABASE_URL")
    supabase_anon_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SUPABASE_ANON_KEY", "SUPABASE_PUBLISHABLE_KEY"),
    )
    supabase_service_role_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SECRET_KEY"),
    )

    # JWT authentication configuration
    jwt_secret_key: str = "your-jwt-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60

    # Gmail OAuth (Google "Web application" client). Only the refresh token is
    # persisted, encrypted with token_encryption_key (a Fernet key).
    gmail_client_id: str | None = None
    gmail_client_secret: str | None = None
    gmail_redirect_uri: str = "http://localhost:8000/api/v1/gmail/callback"
    token_encryption_key: str | None = None

    # Gmail ingestion limits: bounded mailbox scan per sync. The lookback cap
    # is always applied, even on incremental syncs.
    gmail_sync_days: int = 30
    gmail_sync_max_messages: int = 100
    gmail_sync_max_pages: int = 5
    gmail_sync_max_attempts: int = 3


settings = Settings()
