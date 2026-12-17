"""Setting a password from an invitation or reset link."""

import logging
import re
from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.extensions import db
from app.log import redact_tokens
from app.models import Token, TokenPurpose, User
from tests.conftest import PASSWORD, csrf_token, sign_in

NEW_PASSWORD = "a brand new passphrase"
INVALID_LINK = "Посилання недійсне або застаріле"


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def invited(database: None) -> tuple[User, str]:
    user = User(name="bob", email="bob@example.com")
    raw = Token.issue(user, TokenPurpose.INVITE)
    db.session.commit()
    return user, raw


def submit(client: FlaskClient, url: str, password: str = NEW_PASSWORD, confirm: str | None = None):
    data = {"password": password, "confirm": password if confirm is None else confirm}
    return client.post(url, data=data | {"csrf_token": csrf_token(client, url)})


# --- invitation ---


def test_invitation_link_shows_the_form(client: FlaskClient, invited: tuple[User, str]):
    _, raw = invited
    html = client.get(f"/invite/{raw}").get_data(as_text=True)
    assert "bob" in html
    assert html.count('autocomplete="new-password"') == 2


def test_setting_the_password_activates_the_account(client: FlaskClient, invited: tuple[User, str]):
    user, raw = invited
    response = submit(client, f"/invite/{raw}")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
    assert user.is_activated
    assert "Пароль встановлено" in client.get("/login").get_data(as_text=True)
    assert sign_in(client, "bob", NEW_PASSWORD).headers["Location"] == "/"


def test_link_works_only_once(client: FlaskClient, invited: tuple[User, str]):
    _, raw = invited
    submit(client, f"/invite/{raw}")
    assert client.get(f"/invite/{raw}").status_code == 404
    data = {"password": "another passphrase", "confirm": "another passphrase", "csrf_token": csrf_token(client)}
    assert client.post(f"/invite/{raw}", data=data).status_code == 404


@pytest.mark.parametrize("raw", ["unknown", "x" * 300])
def test_unknown_link(client: FlaskClient, invited: tuple[User, str], raw: str):
    response = client.get(f"/invite/{raw}")
    assert response.status_code == 404
    assert INVALID_LINK in response.get_data(as_text=True)


def test_expired_link(client: FlaskClient, invited: tuple[User, str]):
    _, raw = invited
    [token] = list(db.session.scalars(db.select(Token)))
    token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.session.commit()
    assert client.get(f"/invite/{raw}").status_code == 404


def test_link_works_only_for_its_purpose(client: FlaskClient, invited: tuple[User, str]):
    _, raw = invited
    assert client.get(f"/reset/{raw}").status_code == 404


# --- validation ---


def test_passwords_must_match_and_the_link_stays_valid(client: FlaskClient, invited: tuple[User, str]):
    user, raw = invited
    response = submit(client, f"/invite/{raw}", NEW_PASSWORD, "something else")
    assert response.status_code == 200
    assert "Паролі не збігаються" in response.get_data(as_text=True)
    assert not user.is_activated
    assert Token.find(raw, TokenPurpose.INVITE) is not None


def test_minimal_length_comes_from_the_configuration(app: Flask, client: FlaskClient, invited: tuple[User, str]):
    user, raw = invited
    app.config["PASSWORD_MIN_LENGTH"] = 30
    html = submit(client, f"/invite/{raw}").get_data(as_text=True)
    assert "щонайменше 30" in html
    assert not user.is_activated


def test_longest_password(client: FlaskClient, invited: tuple[User, str]):
    user, raw = invited
    assert submit(client, f"/invite/{raw}", "x" * 129).status_code == 200
    assert not user.is_activated
    assert submit(client, f"/invite/{raw}", "x" * 128).status_code == 302


def test_post_without_csrf_token_is_rejected(client: FlaskClient, invited: tuple[User, str]):
    _, raw = invited
    assert client.post(f"/invite/{raw}", data={"password": NEW_PASSWORD, "confirm": NEW_PASSWORD}).status_code == 400


# --- reset ---


def test_reset_replaces_the_password_and_ends_all_sessions(client: FlaskClient, user: User):
    signed_in = client.application.test_client()
    sign_in(signed_in)
    user.failed_logins = 7
    user.last_failed_login_at = datetime.now(UTC)
    user.password_reset_requested_at = datetime.now(UTC)
    raw = Token.issue(user, TokenPurpose.PASSWORD_RESET)
    db.session.commit()

    assert submit(client, f"/reset/{raw}").status_code == 302
    assert signed_in.get("/").status_code == 302, "old sessions end"
    assert user.check_password(NEW_PASSWORD)
    assert not user.check_password(PASSWORD)
    assert user.password_reset_requested_at is None
    assert (user.failed_logins, user.last_failed_login_at) == (0, None)


# --- logs ---


def test_setting_a_password_is_logged_without_the_token(client: FlaskClient, invited: tuple[User, str]):
    user, raw = invited
    with capture_logs() as logs:
        submit(client, f"/invite/{raw}")
    [entry] = [e for e in logs if e["event"] == "password_set"]
    assert (entry["user_id"], entry["purpose"]) == (user.id, "invite")
    assert raw not in str(logs)
    assert NEW_PASSWORD not in str(logs)


@pytest.mark.parametrize("path", ["/invite/", "/reset/"])
def test_access_log_lines_lose_the_token(path: str):
    raw = "Kvv335LP3ej8bmsYeYc6nOBNnkDwD2c_essTuX1sFUw"
    record = logging.LogRecord(
        "werkzeug", logging.INFO, __file__, 1, '%s - - "%s" %s', ("127.0.0.1", f"GET {path}{raw} HTTP/1.1", "200"), None
    )
    assert redact_tokens(record)
    message = record.getMessage()
    assert raw not in message
    assert re.search(rf'"GET {path}\*\*\* HTTP/1.1"', message)
