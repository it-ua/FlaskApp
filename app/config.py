"""Settings of the three environments, read from environment variables and `.env`."""

import secrets
from datetime import timedelta
from typing import Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

Environment = Literal["testing", "development", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]

POSTGRES_DRIVER = "postgresql+psycopg"
SECRET_KEY_MIN_LENGTH = 32
SECRET_KEY_MIN_DISTINCT_CHARS = 10


class EnvSettings(BaseSettings):
    # hide_input_in_errors: otherwise a rejected secret ends up in the startup log
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)


class EnvironmentChoice(EnvSettings):
    app_env: str = "production"


class Settings(EnvSettings):
    password_min_length: int = Field(default=12, ge=1, le=128)
    # Counted from sign-in; the cookie also ends when the browser closes
    session_lifetime_hours: int = Field(default=8, ge=1, le=720)
    log_level: LogLevel = "INFO"
    # Address of the site in links (invitations, password resets); never taken from the request's Host.
    # Production requires it to be set explicitly (see ProductionSettings).
    public_url: str = "http://localhost:5000"

    @field_validator("public_url")
    @classmethod
    def public_url_is_http(cls, value: str) -> str:
        value = value.rstrip("/")
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.query or parts.fragment:
            raise ValueError("PUBLIC_URL must look like https://example.com")
        return value

    def flask_config(self) -> dict[str, Any]:
        return {
            "DEBUG": False,
            "TESTING": False,
            "SESSION_COOKIE_SECURE": False,
            "SESSION_COOKIE_HTTPONLY": True,
            "SESSION_COOKIE_SAMESITE": "Lax",
            "PASSWORD_MIN_LENGTH": self.password_min_length,
            "SESSION_LIFETIME": timedelta(hours=self.session_lifetime_hours),
            "LOG_LEVEL": self.log_level,
            "PUBLIC_URL": self.public_url,
            "TRUSTED_HOSTS": None,
            "HSTS": False,
            "BEHIND_PROXY": False,
        }


class TestingSettings(Settings):
    # DATABASE_URL is deliberately not read: tests drop tables
    test_database_url: str = "sqlite:///:memory:"
    csrf_enabled: bool = True

    def flask_config(self) -> dict[str, Any]:
        return super().flask_config() | {
            "TESTING": True,
            "SECRET_KEY": secrets.token_hex(32),
            "SQLALCHEMY_DATABASE_URI": self.test_database_url,
            "WTF_CSRF_ENABLED": self.csrf_enabled,
            "MAIL_SUPPRESS_SEND": True,
        }


class DevelopmentSettings(Settings):
    log_level: LogLevel = "DEBUG"
    secret_key: SecretStr = Field(min_length=1)
    database_url: str = f"{POSTGRES_DRIVER}://flaskapp:flaskapp@localhost:5432/flaskapp"
    csrf_enabled: bool = True

    def flask_config(self) -> dict[str, Any]:
        return super().flask_config() | {
            "DEBUG": True,
            "SECRET_KEY": self.secret_key.get_secret_value(),
            "SQLALCHEMY_DATABASE_URI": self.database_url,
            "WTF_CSRF_ENABLED": self.csrf_enabled,
        }


class ProductionSettings(Settings):
    secret_key: SecretStr
    database_url: SecretStr
    # Comma-separated host names the site answers to, e.g. "example.com,www.example.com"
    allowed_hosts: str
    csrf_enabled: bool = True

    @field_validator("allowed_hosts")
    @classmethod
    def allowed_hosts_not_empty(cls, value: str) -> str:
        if not [host for host in value.split(",") if host.strip()]:
            raise ValueError("ALLOWED_HOSTS must name at least one host")
        return value

    @field_validator("secret_key")
    @classmethod
    def secret_key_is_strong(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value()
        if len(key) < SECRET_KEY_MIN_LENGTH or len(set(key)) < SECRET_KEY_MIN_DISTINCT_CHARS or "change" in key.lower():
            raise ValueError(
                'SECRET_KEY is weak, generate one: python -c "import secrets; print(secrets.token_hex(32))"'
            )
        return value

    @field_validator("database_url")
    @classmethod
    def database_is_postgresql(cls, value: SecretStr) -> SecretStr:
        try:
            driver = make_url(value.get_secret_value()).drivername
        except ArgumentError:
            driver = None
        if driver != POSTGRES_DRIVER:
            raise ValueError(f"production requires a {POSTGRES_DRIVER}:// DATABASE_URL")
        return value

    @model_validator(mode="after")
    def public_url_is_https_and_allowed(self) -> Self:
        if "public_url" not in self.model_fields_set:
            raise ValueError("PUBLIC_URL is required in production")
        parts = urlsplit(self.public_url)
        if parts.scheme != "https":
            raise ValueError("PUBLIC_URL must use https in production")
        if parts.hostname not in self.trusted_hosts():
            raise ValueError("the host of PUBLIC_URL must be in ALLOWED_HOSTS")
        return self

    def trusted_hosts(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @model_validator(mode="after")
    def csrf_cannot_be_disabled(self) -> Self:
        if not self.csrf_enabled:
            raise ValueError("CSRF cannot be disabled in production")
        return self

    def flask_config(self) -> dict[str, Any]:
        return super().flask_config() | {
            "SESSION_COOKIE_SECURE": True,
            "SECRET_KEY": self.secret_key.get_secret_value(),
            "SQLALCHEMY_DATABASE_URI": self.database_url.get_secret_value(),
            "WTF_CSRF_ENABLED": True,
            "TRUSTED_HOSTS": self.trusted_hosts(),
            "HSTS": True,
            "BEHIND_PROXY": True,
        }


SETTINGS: dict[Environment, type[Settings]] = {
    "testing": TestingSettings,
    "development": DevelopmentSettings,
    "production": ProductionSettings,
}


def load_config(env: str | None = None) -> dict[str, Any]:
    """Return Flask config for `env` (default: APP_ENV). Raises ValueError if it is unsafe or incomplete."""
    name = env or EnvironmentChoice().app_env
    for known, settings_class in SETTINGS.items():
        if name == known:
            return settings_class().flask_config()
    raise ValueError(f"unknown environment {name!r}, expected one of: {', '.join(SETTINGS)}")
