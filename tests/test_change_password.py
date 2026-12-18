"""Changing one's own password: current password required, other sessions end, the current one stays."""

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.models import User
from tests.conftest import PASSWORD, csrf_token, sign_in

URL = "/account/password"
NEW_PASSWORD = "a brand new passphrase"


@pytest.fixture
def client(app: Flask, user: User) -> FlaskClient:
    client = app.test_client()
    sign_in(client)
    return client


def change(client: FlaskClient, current: str = PASSWORD, new: str = NEW_PASSWORD, confirm: str | None = None):
    data = {"current": current, "password": new, "confirm": new if confirm is None else confirm}
    return client.post(URL, data=data | {"csrf_token": csrf_token(client, URL)})


def test_needs_sign_in(app: Flask):
    response = app.test_client().get(URL)
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_form(client: FlaskClient):
    html = client.get(URL).get_data(as_text=True)
    assert html.count('autocomplete="current-password"') == 1
    assert html.count('autocomplete="new-password"') == 2


def test_navbar_links_to_the_form(client: FlaskClient):
    assert f'href="{URL}"' in client.get("/").get_data(as_text=True)


def test_change_ends_other_sessions_and_keeps_this_one(app: Flask, client: FlaskClient, user: User):
    other = app.test_client()
    sign_in(other)
    response = change(client)
    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    assert user.check_password(NEW_PASSWORD)
    assert client.get("/").status_code == 200, "this session stays"
    assert other.get("/").status_code == 302, "other sessions end"


def test_success_message(client: FlaskClient):
    change(client)
    assert "Пароль змінено" in client.get("/").get_data(as_text=True)


def test_session_lifetime_is_not_extended(client: FlaskClient):
    with client.session_transaction() as session:
        signed_in_at = session["signed_in_at"]
    change(client)
    with client.session_transaction() as session:
        assert session["signed_in_at"] == signed_in_at


def test_wrong_current_password(client: FlaskClient, user: User):
    response = change(client, current="wrong")
    assert response.status_code == 200
    assert "Неправильний поточний пароль." in response.get_data(as_text=True)
    assert user.check_password(PASSWORD)
    assert user.failed_logins == 1, "counts like a failed sign-in"


def test_too_many_wrong_attempts_pause_the_change(client: FlaskClient, user: User):
    for _ in range(5):
        change(client, current="wrong")
    html = change(client).get_data(as_text=True)
    assert "спробуйте пізніше" in html
    assert user.check_password(PASSWORD)


@pytest.mark.parametrize(
    ("new", "confirm", "message"),
    [
        (NEW_PASSWORD, "something else", "Паролі не збігаються."),
        ("short", "short", "щонайменше 12"),
        ("x" * 129, "x" * 129, "не більше 128"),
    ],
)
def test_new_password_is_validated(client: FlaskClient, user: User, new: str, confirm: str, message: str):
    response = change(client, new=new, confirm=confirm)
    assert response.status_code == 200
    assert message in response.get_data(as_text=True)
    assert user.check_password(PASSWORD)


def test_post_without_csrf_token_is_rejected(client: FlaskClient):
    data = {"current": PASSWORD, "password": NEW_PASSWORD, "confirm": NEW_PASSWORD}
    assert client.post(URL, data=data).status_code == 400


def test_change_is_logged_without_passwords(client: FlaskClient, user: User):
    with capture_logs() as logs:
        change(client, current="wrong-current")
        change(client)
    events = [e["event"] for e in logs]
    assert "password_change_failed" in events
    assert "password_changed" in events
    assert all(secret not in str(logs) for secret in ("wrong-current", PASSWORD, NEW_PASSWORD))
