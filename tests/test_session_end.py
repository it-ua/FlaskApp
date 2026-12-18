"""A session that ends while a page is open: htmx requests send the whole page to sign-in.

fetch follows a redirect by itself, so a plain 302 would bring the sign-in page into a part of the page (the list,
the sidebar). htmx 4 handles HX-Redirect for any status: 401 with HX-Redirect loads the sign-in page as a whole.
"""

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import User
from tests.conftest import csrf_token, sign_in
from tests.test_user_views import VisibleText

HTMX = {"HX-Request": "true", "HX-Current-URL": "http://localhost:5000/account/password?x=1"}


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def ended(client: FlaskClient, user: User) -> FlaskClient:
    """Signed in, then every session of the user ended (password changed elsewhere, blocked, deleted)."""
    sign_in(client)
    user.end_all_sessions()
    db.session.commit()
    return client


def assert_sends_to_sign_in(response, next_: str = "%2Faccount%2Fpassword%3Fx%3D1") -> None:
    assert response.status_code == 401
    assert response.headers["HX-Redirect"] == f"/login?next={next_}"
    assert "Location" not in response.headers


def test_htmx_get_after_the_session_ended(ended: FlaskClient):
    assert_sends_to_sign_in(ended.get("/account/password", headers=HTMX))


def test_htmx_post_after_the_session_ended(ended: FlaskClient):
    response = ended.post("/ui/sidebar", data={"csrf_token": csrf_token(ended, "/login")}, headers=HTMX)
    assert_sends_to_sign_in(response)


def test_htmx_post_after_the_session_expired(app: Flask, user: User):
    """An expired session cookie takes the CSRF token with it: the request is rejected before the sign-in check."""
    expired = app.test_client()  # no cookie at all, as after PERMANENT_SESSION_LIFETIME
    assert_sends_to_sign_in(expired.post("/ui/sidebar", headers=HTMX))


def test_sign_in_page_explains_why(ended: FlaskClient):
    ended.get("/account/password", headers=HTMX)
    assert "Увійдіть, щоб відкрити цю сторінку." in VisibleText.of(ended.get("/login").get_data(as_text=True))


def test_without_the_current_url_the_request_itself_is_next(ended: FlaskClient):
    response = ended.get("/account/password", headers={"HX-Request": "true"})
    assert_sends_to_sign_in(response, "%2Faccount%2Fpassword")


def test_plain_requests_still_get_a_redirect(ended: FlaskClient):
    response = ended.get("/account/password")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login?next=%2Faccount%2Fpassword"


def test_signed_in_htmx_post_without_csrf_token_is_still_rejected(client: FlaskClient, user: User):
    sign_in(client)
    assert client.post("/ui/sidebar", headers=HTMX).status_code == 400


def test_plain_post_without_session_still_needs_the_csrf_token(app: Flask):
    assert app.test_client().post("/ui/sidebar").status_code == 400
