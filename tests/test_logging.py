"""Logging: sign-in events with their context, never a password or a token."""

import logging
from collections.abc import Iterator

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import event
from structlog.contextvars import merge_contextvars
from structlog.testing import capture_logs
from structlog.typing import EventDict

from app.extensions import db
from app.log import console_formatter
from app.models import User
from tests.conftest import PASSWORD, csrf_token, sign_in

pytestmark = pytest.mark.usefixtures("user")


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def logs() -> Iterator[list[EventDict]]:
    with capture_logs(processors=[merge_contextvars]) as captured:
        yield captured


def events(logs: list[EventDict], name: str) -> list[EventDict]:
    return [entry for entry in logs if entry["event"] == name]


# --- sign-in ---


def test_successful_sign_in_is_logged_with_user_and_ip(client: FlaskClient, user: User, logs: list[EventDict]):
    sign_in(client, "ANN")
    [entry] = events(logs, "sign_in")
    assert entry["log_level"] == "info"
    assert entry["outcome"] == "ok"
    assert entry["user_id"] == user.id
    assert entry["login"] == "ann"
    assert entry["ip"] == "127.0.0.1"


def test_failed_sign_in_is_a_warning(client: FlaskClient, user: User, logs: list[EventDict]):
    sign_in(client, "ann", "wrong")
    [entry] = events(logs, "sign_in")
    assert entry["log_level"] == "warning"
    assert entry["outcome"] == "wrong_password"
    assert entry["user_id"] == user.id


def test_unknown_login_is_not_written_as_typed(client: FlaskClient, logs: list[EventDict]):
    """People type passwords into the login field: an unknown login may be a secret."""
    sign_in(client, "my-secret-pass", "wrong")
    [entry] = events(logs, "sign_in")
    assert entry["outcome"] == "unknown"
    assert "my-secret-pass" not in str(logs)
    assert len(entry["login_hash"]) == 12


def test_passwords_never_reach_the_log(client: FlaskClient, user: User, logs: list[EventDict]):
    sign_in(client, "ann", "wrong-password-typed")
    sign_in(client, "ann")
    assert "wrong-password-typed" not in str(logs)
    assert PASSWORD not in str(logs)
    assert user.password_hash is not None
    assert user.password_hash not in str(logs)


def test_invalid_form_logs_field_names_only(client: FlaskClient, logs: list[EventDict]):
    client.post("/login", data={"login": "ann", "password": "", "csrf_token": csrf_token(client)})
    [entry] = events(logs, "form_invalid")
    assert entry["form"] == "login"
    assert entry["fields"] == ["password"]
    assert events(logs, "sign_in") == []


# --- session end ---


def test_sign_out_is_logged(client: FlaskClient, user: User, logs: list[EventDict]):
    sign_in(client)
    client.post("/logout", data={"csrf_token": csrf_token(client, "/")})
    [entry] = events(logs, "sign_out")
    assert entry["user_id"] == user.id


def test_expired_session_is_logged(client: FlaskClient, user: User, logs: list[EventDict]):
    sign_in(client)
    with client.session_transaction() as session:
        session["signed_in_at"] = "2000-01-01T00:00:00+00:00"
    client.get("/")
    [entry] = events(logs, "session_expired")
    assert entry["user_id"] == user.id


# --- output format ---


def test_text_output_has_time_level_logger_and_fields():
    record = logging.LogRecord("app.auth", logging.WARNING, __file__, 1, "sign_in", None, None)
    line = console_formatter(colors=False).format(record)
    assert "warning" in line
    assert "app.auth" in line
    assert "sign_in" in line
    assert line[:4].isdigit(), "starts with an ISO timestamp"


# --- static files ---


def test_static_files_do_not_touch_the_database(client: FlaskClient):
    sign_in(client)
    queries: list[str] = []
    listener = lambda *args: queries.append(args[2])
    event.listen(db.engine, "before_cursor_execute", listener)
    try:
        with client.get("/static/img/favicon.svg") as response:
            assert response.status_code == 200
    finally:
        event.remove(db.engine, "before_cursor_execute", listener)
    assert queries == []
