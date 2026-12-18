"""«Забув пароль»: the request is recorded for the administrator; the answer never reveals whether the user exists."""

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.models import Token, User
from tests.conftest import PASSWORD, csrf_token, sign_in, without_csrf_tokens

ANSWER = "Запит прийнято. Зверніться до адміністратора, щоб отримати посилання для нового пароля."


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def request_reset(client: FlaskClient, login: str):
    return client.post("/forgot", data={"login": login, "csrf_token": csrf_token(client, "/forgot")})


def test_login_page_links_to_the_form(client: FlaskClient):
    assert 'href="/forgot"' in client.get("/login").get_data(as_text=True)


def test_form(client: FlaskClient):
    html = client.get("/forgot").get_data(as_text=True)
    assert 'name="login"' in html
    assert 'autocomplete="username"' in html


@pytest.mark.parametrize("login", ["ann", "ANN@example.com"])
def test_request_is_recorded(client: FlaskClient, user: User, login: str):
    response = request_reset(client, login)
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
    assert user.password_reset_requested_at is not None
    assert ANSWER in client.get("/login").get_data(as_text=True)


@pytest.mark.usefixtures("user")
def test_unknown_login_gets_the_same_answer(client: FlaskClient):
    known = request_reset(client, "ann")
    known_page = client.get("/login").get_data(as_text=True)
    unknown = request_reset(client, "nobody")
    unknown_page = client.get("/login").get_data(as_text=True)
    assert (known.status_code, known.headers["Location"]) == (unknown.status_code, unknown.headers["Location"])
    assert ANSWER in unknown_page
    assert without_csrf_tokens(known_page) == without_csrf_tokens(unknown_page)


def test_request_changes_nothing_else(client: FlaskClient, user: User):
    signed_in = client.application.test_client()
    sign_in(signed_in)
    request_reset(client, "ann")
    assert user.check_password(PASSWORD), "the password stays"
    assert Token.count() == 0, "the link is made by the administrator"
    assert signed_in.get("/").status_code == 200, "sessions stay"


@pytest.mark.usefixtures("user")
def test_empty_login_is_a_form_error(client: FlaskClient):
    response = request_reset(client, "")
    assert response.status_code == 200
    assert "Введіть логін або email." in response.get_data(as_text=True)


@pytest.mark.usefixtures("user")
def test_post_without_csrf_token_is_rejected(client: FlaskClient):
    assert client.post("/forgot", data={"login": "ann"}).status_code == 400


@pytest.mark.usefixtures("user")
def test_signed_in_user_is_sent_home(client: FlaskClient):
    sign_in(client)
    response = client.get("/forgot")
    assert response.status_code == 302
    assert response.headers["Location"] == "/"


def test_requests_are_logged_without_unknown_logins(client: FlaskClient, user: User):
    with capture_logs() as logs:
        request_reset(client, "ann")
        request_reset(client, "maybe-a-password")
    known, unknown = [e for e in logs if e["event"] == "password_reset_requested"]
    assert (known["user_id"], known["login"]) == (user.id, "ann")
    assert len(unknown["login_hash"]) == 12
    assert "maybe-a-password" not in str(logs)
