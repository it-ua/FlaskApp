"""Settings of the three environments, read from environment variables and `.env`."""

import secrets
from datetime import timedelta
from typing import Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    # Shown in page titles and the navigation bar
    app_name: str = Field(default="FlaskApp", min_length=1)
    password_min_length: int = Field(default=12, ge=1, le=128)
    # PERMANENT_SESSION_LIFETIME: since the last request (Flask refreshes the cookie on each one)
    session_lifetime_hours: int = Field(default=8, ge=1, le=720)
    log_level: LogLevel = "INFO"
    # Rows on one page of a list (db.paginate allows at most 100)
    items_per_page: int = Field(default=20, ge=1, le=100)
    # Times are stored in UTC and shown in this zone (IANA name)
    timezone: str = "Europe/Kyiv"
    # Flask's own settings for external links (url_for(..., _external=True)), also outside a request (CLI)
    server_name: str = "localhost:5000"
    preferred_url_scheme: Literal["http", "https"] = "http"

    @field_validator("timezone")
    @classmethod
    def timezone_exists(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(f"unknown TIMEZONE {value!r}, expected an IANA name like Europe/Kyiv") from error
        return value

    def flask_config(self) -> dict[str, Any]:
        return {
            "DEBUG": False,
            "TESTING": False,
            "APP_NAME": self.app_name,
            "SESSION_COOKIE_SECURE": False,
            "SESSION_COOKIE_HTTPONLY": True,
            "SESSION_COOKIE_SAMESITE": "Lax",
            "PASSWORD_MIN_LENGTH": self.password_min_length,
            "PERMANENT_SESSION_LIFETIME": timedelta(hours=self.session_lifetime_hours),
            "LOG_LEVEL": self.log_level,
            "ITEMS_PER_PAGE": self.items_per_page,
            "TIMEZONE": self.timezone,
            "SERVER_NAME": self.server_name,
            "PREFERRED_URL_SCHEME": self.preferred_url_scheme,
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
    # The compose.yaml container with the .env.example values
    database_url: str = f"{POSTGRES_DRIVER}://postgres:passwd@127.0.0.1:15432/db"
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
    csrf_enabled: bool = True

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
    def server_name_is_set(self) -> Self:
        if "server_name" not in self.model_fields_set:
            raise ValueError("SERVER_NAME is required in production")
        return self

    @model_validator(mode="after")
    def csrf_cannot_be_disabled(self) -> Self:
        if not self.csrf_enabled:
            raise ValueError("CSRF cannot be disabled in production")
        return self

    def flask_config(self) -> dict[str, Any]:
        return super().flask_config() | {
            "SESSION_COOKIE_SECURE": True,
            "PREFERRED_URL_SCHEME": "https",
            "SECRET_KEY": self.secret_key.get_secret_value(),
            "SQLALCHEMY_DATABASE_URI": self.database_url.get_secret_value(),
            "WTF_CSRF_ENABLED": True,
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
