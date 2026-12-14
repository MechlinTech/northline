from app.core.config import Settings


def _clear_supabase_env(monkeypatch) -> None:
    for name in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_PUBLISHABLE_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_SECRET_KEY",
    ):
        monkeypatch.delenv(name, raising=False)


def test_config_defaults():
    """Default settings values must match the configured defaults."""
    settings = Settings(_env_file=None)
    assert settings.app_name == "JobMate AI"
    assert settings.app_version == "0.1.0"
    assert settings.debug is False
    assert settings.host == "0.0.0.0"
    assert settings.port == 8000
    assert settings.openai_api_key is None


def test_env_var_override_app_name(monkeypatch):
    monkeypatch.setenv("APP_NAME", "JobMate AI Test")
    settings = Settings(_env_file=None)
    assert settings.app_name == "JobMate AI Test"


def test_env_var_override_debug_true(monkeypatch):
    monkeypatch.setenv("DEBUG", "true")
    settings = Settings(_env_file=None)
    assert settings.debug is True


def test_env_var_override_port(monkeypatch):
    monkeypatch.setenv("PORT", "9000")
    settings = Settings(_env_file=None)
    assert settings.port == 9000


def test_env_var_case_insensitive(monkeypatch):
    monkeypatch.setenv("app_version", "9.9.9")
    settings = Settings(_env_file=None)
    assert settings.app_version == "9.9.9"


def test_openai_api_key_none_by_default():
    settings = Settings(_env_file=None)
    assert settings.openai_api_key is None


def test_groq_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.groq_model == "openai/gpt-oss-120b"
    assert settings.groq_timeout_seconds == 30.0
    assert settings.groq_max_retries == 2
    assert settings.groq_retry_backoff_seconds == 1.0


def test_env_var_override_groq_settings(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_MODEL", "test-model")
    monkeypatch.setenv("GROQ_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("GROQ_MAX_RETRIES", "4")

    settings = Settings(_env_file=None)

    assert settings.groq_api_key == "test-key"
    assert settings.groq_model == "test-model"
    assert settings.groq_timeout_seconds == 5.0
    assert settings.groq_max_retries == 4


def test_redis_url_none_by_default(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    settings = Settings(_env_file=None)
    assert settings.redis_url is None


def test_env_var_override_redis_url(monkeypatch):
    monkeypatch.setenv("REDIS_URL", "redis://example:6379/1")
    settings = Settings(_env_file=None)
    assert settings.redis_url == "redis://example:6379/1"


def test_supabase_publishable_and_secret_aliases(monkeypatch):
    """The .env.example names (PUBLISHABLE/SECRET) must populate Storage keys."""
    _clear_supabase_env(monkeypatch)
    monkeypatch.setenv("SUPABASE_URL", "https://demo.supabase.co")
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "pub")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "secret")

    settings = Settings(_env_file=None)

    assert settings.supabase_anon_key == "pub"
    assert settings.supabase_service_role_key == "secret"


def test_supabase_classic_key_names_still_work(monkeypatch):
    _clear_supabase_env(monkeypatch)
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service")

    settings = Settings(_env_file=None)

    assert settings.supabase_anon_key == "anon"
    assert settings.supabase_service_role_key == "service"
