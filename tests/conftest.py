import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from flask import Flask

from app import create_app
from app.extensions import db

CONFIG_VARIABLES = (
    "APP_ENV",
    "SECRET_KEY",
    "DATABASE_URL",
    "TEST_DATABASE_URL",
    "CSRF_ENABLED",
    "DEBUG",
    "PASSWORD_MIN_LENGTH",
    "ALLOWED_HOSTS",
)


# Set TEST_DATABASE_URL to run the suite on PostgreSQL (on demand, not in CI). It is read once here, because
# every test starts without it (see below) and only the `app` fixture hands it back.
CI_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Tests must not depend on the developer's shell or local .env file."""
    for name in CONFIG_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> Iterator[Flask]:
    if CI_DATABASE_URL:
        monkeypatch.setenv("TEST_DATABASE_URL", CI_DATABASE_URL)
    app = create_app("testing")
    yield app
    # Close pooled connections (SQLite in-memory otherwise gives ResourceWarning).
    # Outside the app context: disposing inside it breaks the session teardown.
    with app.app_context():
        db.engine.dispose()


@pytest.fixture
def database(app: Flask) -> Iterator[None]:
    """Fresh schema for one test; works on SQLite in memory and on TEST_DATABASE_URL."""
    with app.app_context():
        db.create_all()
        yield
        db.session.remove()
        db.drop_all()
