from pathlib import Path

import pytest

from app import create_app

STRONG_KEY = "k" * 16 + "7f3a9c1e5b8d2046" * 2
POSTGRES_URL = "postgresql+psycopg://user:password@db:5432/db"


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("SECRET_KEY", STRONG_KEY)
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    monkeypatch.setenv("ALLOWED_HOSTS", "example.com")
    monkeypatch.setenv("PUBLIC_URL", "https://example.com")
    return monkeypatch


@pytest.fixture
def development_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("SECRET_KEY", "development-only-key")
    return monkeypatch


# --- choosing the environment ---


def test_environment_is_taken_from_app_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "testing")
    assert create_app().testing


def test_default_environment_is_production(production_env: pytest.MonkeyPatch):
    app = create_app()
    assert not app.testing
    assert not app.debug
    assert app.config["SESSION_COOKIE_SECURE"]


def test_unknown_environment_is_rejected():
    with pytest.raises(ValueError):
        create_app("staging")


# --- testing ---


def test_testing_needs_no_variables():
    app = create_app("testing")
    assert app.testing
    assert not app.debug
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    assert app.config["MAIL_SUPPRESS_SEND"]


def test_testing_database_can_be_replaced(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("TEST_DATABASE_URL", POSTGRES_URL)
    assert create_app("testing").config["SQLALCHEMY_DATABASE_URI"] == POSTGRES_URL


def test_testing_ignores_database_url(monkeypatch: pytest.MonkeyPatch):
    """Tests drop tables, so they must never pick up a working database."""
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URL)
    assert create_app("testing").config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"


# --- development ---


def test_development_enables_debug(development_env: pytest.MonkeyPatch):
    app = create_app("development")
    assert app.debug
    assert app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://")
    assert not app.config["SESSION_COOKIE_SECURE"]


# --- CSRF ---


def test_csrf_is_enabled_in_testing_by_default():
    assert create_app("testing").config["WTF_CSRF_ENABLED"]


def test_csrf_is_enabled_in_development_by_default(development_env: pytest.MonkeyPatch):
    assert create_app("development").config["WTF_CSRF_ENABLED"]


@pytest.mark.parametrize("env", ["testing", "development"])
def test_csrf_can_be_disabled_outside_production(env: str, development_env: pytest.MonkeyPatch):
    development_env.setenv("CSRF_ENABLED", "false")
    assert not create_app(env).config["WTF_CSRF_ENABLED"]


def test_production_refuses_to_start_with_csrf_disabled(production_env: pytest.MonkeyPatch):
    production_env.setenv("CSRF_ENABLED", "false")
    with pytest.raises(ValueError):
        create_app("production")


# --- production safety ---


@pytest.mark.parametrize("missing", ["SECRET_KEY", "DATABASE_URL"])
def test_production_requires_variable(missing: str, production_env: pytest.MonkeyPatch):
    production_env.delenv(missing)
    with pytest.raises(ValueError):
        create_app("production")


@pytest.mark.parametrize("weak_key", ["", "short-key", "a" * 64, "change-me-change-me-change-me-change-me"])
def test_production_rejects_weak_secret_key(weak_key: str, production_env: pytest.MonkeyPatch):
    production_env.setenv("SECRET_KEY", weak_key)
    with pytest.raises(ValueError):
        create_app("production")


@pytest.mark.parametrize(
    "url",
    [
        "sqlite:///app.sqlite3",
        "mysql://user:password@db/db",
        "postgresql://user:password@db/db",  # means psycopg2, which is not installed
        "not-a-url",
    ],
)
def test_production_starts_only_on_postgresql(url: str, production_env: pytest.MonkeyPatch):
    production_env.setenv("DATABASE_URL", url)
    with pytest.raises(ValueError):
        create_app("production")


@pytest.mark.parametrize(
    ("variable", "value"),
    [("SECRET_KEY", "leaked-value"), ("DATABASE_URL", "mysql://user:leaked-value@db/db")],
)
def test_configuration_error_does_not_reveal_secrets(variable: str, value: str, production_env: pytest.MonkeyPatch):
    production_env.setenv(variable, value)
    with pytest.raises(ValueError) as error:
        create_app("production")
    assert "leaked-value" not in str(error.value)


def test_production_ignores_debug_variable(production_env: pytest.MonkeyPatch):
    production_env.setenv("DEBUG", "true")
    assert not create_app("production").debug


def test_production_session_cookie(production_env: pytest.MonkeyPatch):
    config = create_app("production").config
    assert config["SESSION_COOKIE_SECURE"]
    assert config["SESSION_COOKIE_HTTPONLY"]
    assert config["SESSION_COOKIE_SAMESITE"] == "Lax"


# --- password policy ---


def test_password_min_length_default():
    assert create_app("testing").config["PASSWORD_MIN_LENGTH"] == 12


def test_password_min_length_from_environment(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PASSWORD_MIN_LENGTH", "15")
    assert create_app("testing").config["PASSWORD_MIN_LENGTH"] == 15


# --- .env.example ---


def test_env_example_builds_database_url_from_postgres_variables(tmp_path: Path):
    """DATABASE_URL in .env.example is composed with ${VAR}; python-dotenv must expand it."""
    example = Path(__file__).parent.parent / ".env.example"
    (tmp_path / ".env").write_text(example.read_text())
    config = create_app("development").config
    assert config["SQLALCHEMY_DATABASE_URI"] == "postgresql+psycopg://postgres:passwd@127.0.0.1:15432/db"


# --- allowed hosts ---


def test_production_requires_allowed_hosts(production_env: pytest.MonkeyPatch):
    production_env.delenv("ALLOWED_HOSTS")
    with pytest.raises(ValueError):
        create_app("production")


def test_production_allowed_hosts_are_comma_separated(production_env: pytest.MonkeyPatch):
    production_env.setenv("ALLOWED_HOSTS", "example.com, www.example.com")
    assert create_app("production").config["TRUSTED_HOSTS"] == ["example.com", "www.example.com"]


def test_development_and_testing_accept_any_host(development_env: pytest.MonkeyPatch):
    assert create_app("development").config["TRUSTED_HOSTS"] is None
    assert create_app("testing").config["TRUSTED_HOSTS"] is None


# --- public URL ---


def test_public_url_defaults_to_the_development_server(development_env: pytest.MonkeyPatch):
    assert create_app("development").config["PUBLIC_URL"] == "http://localhost:5000"
    assert create_app("testing").config["PUBLIC_URL"] == "http://localhost:5000"


def test_public_url_loses_the_trailing_slash(development_env: pytest.MonkeyPatch):
    development_env.setenv("PUBLIC_URL", "http://localhost:8000/")
    assert create_app("development").config["PUBLIC_URL"] == "http://localhost:8000"


@pytest.mark.parametrize("url", ["localhost:5000", "ftp://example.com", "https://", "https://example.com/?x=1"])
def test_public_url_must_be_an_http_address(development_env: pytest.MonkeyPatch, url: str):
    development_env.setenv("PUBLIC_URL", url)
    with pytest.raises(ValueError):
        create_app("development")


def test_production_requires_public_url(production_env: pytest.MonkeyPatch):
    production_env.delenv("PUBLIC_URL")
    with pytest.raises(ValueError):
        create_app("production")


def test_production_public_url_uses_https(production_env: pytest.MonkeyPatch):
    production_env.setenv("PUBLIC_URL", "http://example.com")
    with pytest.raises(ValueError):
        create_app("production")


def test_production_public_url_host_is_allowed(production_env: pytest.MonkeyPatch):
    production_env.setenv("PUBLIC_URL", "https://other.example.com")
    with pytest.raises(ValueError):
        create_app("production")
