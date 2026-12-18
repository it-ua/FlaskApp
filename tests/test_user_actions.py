"""Blocking and unblocking, new invitation and password links from the user page."""

import re

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.extensions import db
from app.models import Role, TokenPurpose, User
from app.models.user import load_user
from app.services.auth import link_user
from app.services.user import UserError, block_user, delete_user, issue_password_reset, reissue_invite, unblock_user
from tests.conftest import PASSWORD, csrf_token, sign_in
from tests.test_user_views import VisibleText


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def add(name: str, role: Role = Role.USER, *, activated: bool = True) -> User:
    user = User(name=name, email=f"{name}@example.com", role=role)
    if activated:
        user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture
def admin(database: None) -> User:
    return add("root", Role.ADMIN)


@pytest.fixture
def admin_client(client: FlaskClient, admin: User) -> FlaskClient:
    sign_in(client, admin.name)
    return client


@pytest.fixture
def bob(database: None) -> User:
    return add("bob")


def post(client: FlaskClient, url: str, token_page: str = "/"):
    """POST with the CSRF token of the session, taken from a page with a form (/login before sign-in)."""
    return client.post(url, data={"csrf_token": csrf_token(client, token_page)})


def page_text(client: FlaskClient, user: User) -> str:
    return VisibleText.of(client.get(f"/users/{user.id}").get_data(as_text=True))


# --- service ---


def test_blocking_ends_every_session_and_is_logged(admin: User, bob: User):
    session_id = bob.get_id()
    with capture_logs() as logs:
        block_user(bob, admin)
    assert bob.is_blocked
    assert not bob.is_active
    assert load_user(session_id) is None
    assert logs == [{"event": "user_blocked", "admin_id": admin.id, "user_id": bob.id, "log_level": "info"}]


def test_admin_cannot_block_themselves(admin: User):
    with pytest.raises(UserError):
        block_user(admin, admin)
    assert not admin.is_blocked


def test_unblocking_is_logged(admin: User, bob: User):
    block_user(bob, admin)
    with capture_logs() as logs:
        unblock_user(bob, admin)
    assert not bob.is_blocked
    assert logs == [{"event": "user_unblocked", "admin_id": admin.id, "user_id": bob.id, "log_level": "info"}]


def test_links_are_logged_with_the_admin(admin: User, bob: User):
    ann = add("ann", activated=False)
    with capture_logs() as logs:
        reissue_invite(ann, admin=admin)
        issue_password_reset(bob, admin=admin)
    assert [(log["event"], log["admin_id"], log["user_id"]) for log in logs] == [
        ("invitation_issued", admin.id, ann.id),
        ("password_reset_issued", admin.id, bob.id),
    ]


# --- access ---

ACTIONS = ["block", "unblock", "invite", "reset-link"]


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_need_sign_in(client: FlaskClient, bob: User, action: str):
    response = post(client, f"/users/{bob.id}/{action}", token_page="/login")
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=")


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_are_forbidden_to_users(client: FlaskClient, user: User, bob: User, action: str):
    sign_in(client)
    assert post(client, f"/users/{bob.id}/{action}").status_code == 403


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_change_state_only_by_post(admin_client: FlaskClient, bob: User, action: str):
    assert admin_client.get(f"/users/{bob.id}/{action}").status_code == 405


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_need_the_csrf_token(admin_client: FlaskClient, bob: User, action: str):
    assert admin_client.post(f"/users/{bob.id}/{action}").status_code == 400


@pytest.mark.parametrize("action", ACTIONS)
def test_actions_on_a_deleted_user_are_not_found(admin_client: FlaskClient, admin: User, bob: User, action: str):
    delete_user(bob, admin)
    assert post(admin_client, f"/users/{bob.id}/{action}").status_code == 404


# --- blocking ---


def test_block_and_unblock_from_the_user_page(admin_client: FlaskClient, bob: User):
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(rf'<form method="post" action="/users/{bob.id}/block"', html)

    response = post(admin_client, f"/users/{bob.id}/block")
    assert response.status_code == 303
    assert response.headers["Location"] == f"/users/{bob.id}"
    assert bob.is_blocked
    text = page_text(admin_client, bob)
    assert "Користувача заблоковано, його сесії завершено." in text
    assert "Стан Заблокований" in text

    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(rf'<form method="post" action="/users/{bob.id}/unblock"', html)
    post(admin_client, f"/users/{bob.id}/unblock")
    assert not bob.is_blocked
    assert "Користувача розблоковано." in page_text(admin_client, bob)


def test_own_page_has_no_block_button(admin_client: FlaskClient, admin: User):
    assert "/block" not in admin_client.get(f"/users/{admin.id}").get_data(as_text=True)


def test_admin_cannot_block_themselves_by_a_crafted_request(admin_client: FlaskClient, admin: User):
    response = post(admin_client, f"/users/{admin.id}/block")
    assert response.status_code == 303
    assert not admin.is_blocked
    assert "Себе заблокувати не можна." in page_text(admin_client, admin)


# --- links ---


def test_new_invitation_for_a_user_without_password(admin_client: FlaskClient):
    ann = add("ann", activated=False)
    html = admin_client.get(f"/users/{ann.id}").get_data(as_text=True)
    assert re.search(rf'<form method="post" action="/users/{ann.id}/invite"', html)
    assert f"/users/{ann.id}/reset-link" not in html

    response = post(admin_client, f"/users/{ann.id}/invite")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    link = re.search(r'value="http://localhost:5000/invite/([^"]+)"', response.get_data(as_text=True))
    assert link
    assert link_user(link.group(1), TokenPurpose.INVITE) is ann
    assert "Нове запрошення для ann" in VisibleText.of(response.get_data(as_text=True))


def test_password_link_for_an_activated_user(admin_client: FlaskClient, bob: User):
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(rf'<form method="post" action="/users/{bob.id}/reset-link"', html)
    assert f"/users/{bob.id}/invite" not in html

    response = post(admin_client, f"/users/{bob.id}/reset-link")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    link = re.search(r'value="http://localhost:5000/reset/([^"]+)"', response.get_data(as_text=True))
    assert link
    assert link_user(link.group(1), TokenPurpose.PASSWORD_RESET) is bob
    text = VisibleText.of(response.get_data(as_text=True))
    assert "Посилання для нового пароля bob" in text
    assert "Діє 30 хв" in text


@pytest.mark.parametrize(("action", "activated"), [("invite", True), ("reset-link", False)])
def test_wrong_link_kind_is_refused(admin_client: FlaskClient, action: str, activated: bool):
    ann = add("ann", activated=activated)
    response = post(admin_client, f"/users/{ann.id}/{action}")
    assert response.status_code == 303
    assert response.headers["Location"] == f"/users/{ann.id}"
    text = page_text(admin_client, ann)
    assert "Для цього користувача таке посилання видати не можна." in text
