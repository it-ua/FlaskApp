"""Sign-in and sign-out pages, closed-by-default access, session lifetime."""

from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import User
from app.views.auth import is_public
from tests.conftest import PASSWORD, csrf_token, sign_in, without_csrf_tokens

FAILURE_MESSAGE = "Не вдалося увійти. Перевірте логін і пароль або спробуйте пізніше."


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


# --- closed by default ---


def test_pages_need_sign_in(client: FlaskClient):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login?next=%2F"


def test_public_endpoints_stay_open(client: FlaskClient):
    assert client.get("/health").status_code == 200
    assert client.get("/login").status_code == 200
    with client.get("/static/img/favicon.svg") as response:
        assert response.status_code == 200


def test_unknown_url_is_404_not_a_redirect(client: FlaskClient):
    assert client.get("/no-such-page").status_code == 404


def test_every_endpoint_is_public_or_protected(app: Flask):
    """A new view is closed unless marked @public; this lists what is open."""
    with app.app_context():
        public = {rule.endpoint for rule in app.url_map.iter_rules() if is_public(rule.endpoint)}
    assert public == {
        "auth.login",
        "auth.forgot_password",
        "auth.accept_invite",
        "auth.reset_password",
        "main.health",
        "static",
    }


# --- sign-in page ---


def test_login_form(client: FlaskClient):
    html = client.get("/login").get_data(as_text=True)
    assert 'name="csrf_token"' in html
    assert 'autocomplete="username"' in html
    assert 'autocomplete="current-password"' in html
    assert 'method="post"' in html


@pytest.mark.usefixtures("user")
@pytest.mark.parametrize("login", ["ann", "ANN@example.com"])
def test_sign_in_by_name_or_email(client: FlaskClient, login: str):
    response = sign_in(client, login)
    assert response.status_code == 302
    assert response.headers["Location"] == "/"
    assert "ann" in client.get("/").get_data(as_text=True)


@pytest.mark.usefixtures("user")
def test_every_failure_shows_the_same_page(client: FlaskClient):
    wrong = sign_in(client, "ann", "wrong").get_data(as_text=True)
    unknown = sign_in(client, "nobody", "wrong").get_data(as_text=True)
    assert FAILURE_MESSAGE in wrong

    def normalized(html: str) -> str:  # the typed login is echoed back into the form
        return without_csrf_tokens(html).replace("ann", "").replace("nobody", "")

    assert normalized(wrong) == normalized(unknown)
    assert client.get("/").status_code == 302


@pytest.mark.usefixtures("user")
def test_password_is_not_echoed_back(client: FlaskClient):
    assert "secret-typo" not in sign_in(client, "ann", "secret-typo").get_data(as_text=True)


def test_post_without_csrf_token_is_rejected(client: FlaskClient, user: User):
    assert client.post("/login", data={"login": "ann", "password": PASSWORD}).status_code == 400


@pytest.mark.usefixtures("user")
def test_signed_in_user_is_sent_from_login_to_home(client: FlaskClient):
    sign_in(client)
    response = client.get("/login")
    assert response.status_code == 302
    assert response.headers["Location"] == "/"


# --- next ---


@pytest.mark.usefixtures("user")
def test_next_relative_path_is_followed(client: FlaskClient):
    assert sign_in(client, next_="/?page=2").headers["Location"] == "/?page=2"


@pytest.mark.usefixtures("user")
@pytest.mark.parametrize(
    "target",
    ["https://evil.test/", "//evil.test/", "/\\evil.test", "javascript:alert(1)", "evil.test", "", "/\r\nX: y"],
)
def test_next_outside_the_site_is_ignored(client: FlaskClient, target: str):
    assert sign_in(client, next_=target).headers["Location"] == "/"


# --- session ---


@pytest.mark.usefixtures("user")
def test_session_cookie_ends_with_the_browser(client: FlaskClient):
    cookies = sign_in(client).headers.getlist("Set-Cookie")
    session_cookie = next(c for c in cookies if c.startswith("session="))
    assert "Expires" not in session_cookie
    assert "HttpOnly" in session_cookie
    assert "SameSite=Lax" in session_cookie
    assert not any(c.startswith("remember_token=") for c in cookies)


@pytest.mark.usefixtures("user")
def test_session_expires_after_its_lifetime(client: FlaskClient, app: Flask):
    sign_in(client)
    with client.session_transaction() as session:
        session["signed_in_at"] = (
            datetime.now(UTC) - app.config["SESSION_LIFETIME"] - timedelta(seconds=1)
        ).isoformat()
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login")


def test_ending_all_sessions_signs_the_user_out(client: FlaskClient, user: User):
    sign_in(client)
    user.end_all_sessions()
    db.session.commit()
    assert client.get("/").status_code == 302


def test_blocking_signs_the_user_out(client: FlaskClient, user: User):
    sign_in(client)
    user.is_blocked = True
    db.session.commit()
    assert client.get("/").status_code == 302


# --- sign-out ---


@pytest.mark.usefixtures("user")
def test_logout_only_by_post(client: FlaskClient):
    sign_in(client)
    assert client.get("/logout").status_code == 405


@pytest.mark.usefixtures("user")
def test_logout_needs_csrf_token(client: FlaskClient):
    sign_in(client)
    assert client.post("/logout").status_code == 400
    assert client.get("/").status_code == 200


@pytest.mark.usefixtures("user")
def test_logout(client: FlaskClient):
    sign_in(client)
    response = client.post("/logout", data={"csrf_token": csrf_token(client, "/")})
    assert response.status_code == 302
    assert response.headers["Location"] == "/login"
    assert client.get("/").status_code == 302


@pytest.mark.usefixtures("user")
def test_navbar_shows_user_and_logout_form(client: FlaskClient):
    sign_in(client)
    html = client.get("/").get_data(as_text=True)
    assert "ann" in html
    assert 'action="/logout"' in html
