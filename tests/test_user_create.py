"""Creating a user: form for administrators, invitation link shown once with a copy button."""

import re
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.extensions import db
from app.models import Role, TokenPurpose, User
from app.services.auth import link_user
from app.services.user import UserError, create_user
from tests.conftest import PASSWORD, csrf_token, sign_in
from tests.test_user_views import VisibleText

URL = "/users/new"
STATIC = Path(__file__).parent.parent / "app" / "static"


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def admin(database: None) -> User:
    admin = User(name="root", email="root@example.com", role=Role.ADMIN)
    admin.set_password(PASSWORD)
    db.session.add(admin)
    db.session.commit()
    return admin


@pytest.fixture
def admin_client(client: FlaskClient, admin: User) -> FlaskClient:
    sign_in(client, admin.name)
    return client


def post(client: FlaskClient, **data: str):
    return client.post(URL, data={"role": "user"} | data | {"csrf_token": csrf_token(client, URL)})


def field_errors(html: str, field: str) -> list[str]:
    errors = re.search(rf'<ul id="{field}-errors"[^>]*>(.*?)</ul>', html, re.DOTALL)
    return re.findall(r"<li>(.*?)</li>", errors.group(1)) if errors else []


# --- service ---


@pytest.mark.parametrize(
    ("name", "email", "field"), [("root", "new@example.com", "name"), ("new", "ROOT@example.com", "email")]
)
def test_taken_field_is_named(admin: User, name: str, email: str, field: str):
    with pytest.raises(UserError) as error:
        create_user(name, email)
    assert error.value.field == field


def test_creation_is_logged_with_the_admin(admin: User):
    with capture_logs() as logs:
        user, _ = create_user("ann", "ann@example.com", Role.USER, admin=admin)
    assert logs == [
        {"event": "user_created", "admin_id": admin.id, "user_id": user.id, "role": "user", "log_level": "info"}
    ]


# --- access ---


def test_form_needs_sign_in(client: FlaskClient):
    response = client.get(URL)
    assert response.status_code == 302
    assert response.headers["Location"] == "/login?next=%2Fusers%2Fnew"


def test_form_is_forbidden_to_users(client: FlaskClient, user: User):
    sign_in(client)
    assert client.get(URL).status_code == 403


def test_user_list_links_to_the_form(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    assert re.search(r'<a href="/users/new"[^>]*>.*?Додати користувача', html, re.DOTALL)


# --- form ---


def test_form_asks_for_login_email_and_role(admin_client: FlaskClient):
    html = admin_client.get(URL).get_data(as_text=True)
    assert re.search(r'<form method="post" action="/users/new"', html)
    for field in ('name="name"', 'name="email"', '<select[^>]*name="role"'):
        assert re.search(field, html)
    assert re.search(r'<option selected value="user">Користувач</option>', html), "an ordinary user by default"
    assert '<option value="admin">Адміністратор</option>' in html


def test_new_user_gets_an_invitation_link_shown_once(admin_client: FlaskClient):
    response = post(admin_client, name=" Ann ", email="Ann@Example.com", role="admin")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store", "the link must not stay in a cache"
    html = response.get_data(as_text=True)
    field = re.search(r'<input[^>]*value="http://localhost:5000/invite/([^"]+)"[^>]*>', html)
    assert field, "the link in a field"
    assert "readonly" in field.group(0)
    user = link_user(field.group(1), TokenPurpose.INVITE)
    assert user is not None
    assert (user.name, user.email, user.role, user.is_activated) == ("ann", "ann@example.com", Role.ADMIN, False)
    text = VisibleText.of(html)
    assert "Користувача ann створено" in text
    assert "Посилання показується лише зараз" in text
    assert re.search(rf'<a href="/users/{user.id}"', html)


@pytest.mark.parametrize(
    ("data", "field", "error"),
    [
        ({"name": "", "email": "ann@example.com"}, "name", "Введіть логін."),
        (
            {"name": "an", "email": "ann@example.com"},
            "name",
            "Від 3 до 32 символів: латинські літери, цифри, крапка, _ і -.",
        ),
        (
            {"name": "ann@x", "email": "ann@example.com"},
            "name",
            "Від 3 до 32 символів: латинські літери, цифри, крапка, _ і -.",
        ),
        ({"name": "ann", "email": ""}, "email", "Введіть email."),
        ({"name": "ann", "email": "ann.example.com"}, "email", "Некоректний email."),
        ({"name": "root", "email": "ann@example.com"}, "name", "Цей логін уже зайнятий."),
        ({"name": "ann", "email": "root@example.com"}, "email", "Цей email уже зайнятий."),
    ],
)
def test_invalid_data_shows_the_form_again(admin_client: FlaskClient, data: dict[str, str], field: str, error: str):
    response = post(admin_client, **data)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert field_errors(html, field) == [error]
    assert "/invite/" not in html
    assert db.session.query(User).count() == 1


def test_unknown_role_is_rejected(admin_client: FlaskClient):
    html = post(admin_client, name="ann", email="ann@example.com", role="owner").get_data(as_text=True)
    assert field_errors(html, "role")
    assert db.session.query(User).count() == 1


def test_form_needs_the_csrf_token(admin_client: FlaskClient):
    assert admin_client.post(URL, data={"name": "ann", "email": "ann@example.com", "role": "user"}).status_code == 400


# --- copy button ---


def test_link_has_a_copy_button_for_browsers_that_can(admin_client: FlaskClient):
    """Alpine (CSP build): no inline code, the component is in static/js/app.js; without JS only the field is left."""
    html = post(admin_client, name="ann", email="ann@example.com").get_data(as_text=True)
    assert re.search(r'<div[^>]*x-data="copyField"', html)
    assert re.search(r'<input[^>]*x-ref="field"', html)
    assert re.search(r'<template x-if="supported">\s*<button type="button"[^>]*@click="copy"', html)
    assert "copyField" in (STATIC / "js" / "app.js").read_text()
