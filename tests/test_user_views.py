"""User list: administrators only."""

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import Role, User
from tests.conftest import PASSWORD, sign_in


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


# --- access ---


def test_user_list_needs_sign_in(client: FlaskClient):
    response = client.get("/users")
    assert response.status_code == 302
    assert response.headers["Location"] == "/login?next=%2Fusers"


@pytest.mark.usefixtures("user")
def test_user_list_is_forbidden_to_users(client: FlaskClient):
    sign_in(client)
    response = client.get("/users")
    assert response.status_code == 403
    html = response.get_data(as_text=True)
    assert "Доступ заборонено" in html
    assert 'aria-label="Головна навігація"' in html, "error pages use the base layout"


@pytest.mark.usefixtures("admin")
def test_user_list_opens_for_admins(client: FlaskClient):
    sign_in(client, "root")
    assert client.get("/users").status_code == 200


# --- navigation ---


@pytest.mark.usefixtures("user", "admin")
@pytest.mark.parametrize(("login", "shown"), [("ann", False), ("root", True)])
def test_navbar_links_the_user_list_for_admins_only(client: FlaskClient, login: str, shown: bool):
    sign_in(client, login)
    assert ('href="/users"' in client.get("/").get_data(as_text=True)) is shown


# --- error pages ---


def test_not_found_page_uses_the_base_layout(client: FlaskClient):
    response = client.get("/no-such-page")
    assert response.status_code == 404
    html = response.get_data(as_text=True)
    assert "Сторінку не знайдено" in html
    assert 'aria-label="Головна навігація"' in html
