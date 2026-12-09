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
)


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Tests must not depend on the developer's shell or local .env file."""
    for name in CONFIG_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def app() -> Iterator[Flask]:
    app = create_app("testing")
    yield app
    # Close pooled connections (SQLite in-memory otherwise gives ResourceWarning).
    # Outside the app context: disposing inside it breaks the session teardown.
    with app.app_context():
        db.engine.dispose()
