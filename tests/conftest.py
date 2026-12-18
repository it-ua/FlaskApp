import os
import re
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote

import pytest
from flask import Flask, g
from flask.testing import FlaskClient

from app import create_app
from app.extensions import db
from app.models import User

CONFIG_VARIABLES = (
    "APP_ENV",
    "APP_NAME",
    "ITEMS_PER_PAGE",
    "TIMEZONE",
    "SECRET_KEY",
    "DATABASE_URL",
    "TEST_DATABASE_URL",
    "CSRF_ENABLED",
    "DEBUG",
    "PASSWORD_MIN_LENGTH",
    "SESSION_LIFETIME_HOURS",
    "LOG_LEVEL",
    "SERVER_NAME",
    "PREFERRED_URL_SCHEME",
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

    @app.teardown_request
    def fresh_g(_: BaseException | None) -> None:
        # Tests keep one app context for all requests, so `g` would carry values cached by
        # Flask-Login (the user) and Flask-WTF (the CSRF token) into the next request.
        # A real server starts every request with a fresh `g`.
        for name in list(g):
            g.pop(name)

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


PASSWORD = "correct horse battery"


def csrf_token(client: FlaskClient, path: str = "/login") -> str:
    html = client.get(path).get_data(as_text=True)
    match = re.search(r'<input[^>]*name="csrf_token"[^>]*value="([^"]+)"', html) or re.search(
        r'<input[^>]*value="([^"]+)"[^>]*name="csrf_token"', html
    )
    assert match, f"no CSRF token on {path}"
    return match.group(1)


CSRF_VALUES = re.compile(r'("X-CSRFToken": "|name="csrf_token"[^>]*value=")[^"]+')


def without_csrf_tokens(html: str) -> str:
    """CSRF tokens carry a timestamp in seconds: two pages differ in them when a second passes between requests."""
    return CSRF_VALUES.sub(r"\1<csrf>", html)


def sign_in(client: FlaskClient, login: str = "ann", password: str = PASSWORD, next_: str | None = None):
    url = "/login" if next_ is None else f"/login?next={quote(next_, safe='')}"
    return client.post(url, data={"login": login, "password": password, "csrf_token": csrf_token(client)})


@pytest.fixture
def user(database: None) -> User:
    user = User(name="ann", email="ann@example.com")
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


APP_SOURCES = "\n".join(
    path.read_text() for path in (Path(__file__).parent.parent / "app").rglob("*") if path.suffix in {".html", ".py"}
)


def assert_tailwind_finds_classes(html: str) -> None:
    """Tailwind scans source files as text: a class built from pieces (btn-{{ kind }}) never gets into the CSS."""
    for value in re.findall(r'class="([^"]*)"', html):
        for name in value.split():
            assert re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", APP_SOURCES), (
                f"{name!r} is not in app/ as a whole word"
            )
