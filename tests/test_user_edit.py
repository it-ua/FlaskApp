"""Editing a user: login, email and role; an administrator cannot change their own role."""

import re

import pytest
from flask import Flask
from flask.testing import FlaskClient
from structlog.testing import capture_logs

from app.extensions import db
from app.models import Role, User
from app.services.user import UserError, delete_user, update_user
from tests.conftest import PASSWORD, csrf_token, sign_in
from tests.test_user_create import field_errors
from tests.test_user_views import VisibleText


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


@pytest.fixture
def bob(database: None) -> User:
    bob = User(name="bob", email="bob@example.com")
    db.session.add(bob)
    db.session.commit()
    return bob


def url(user: User) -> str:
    return f"/users/{user.id}/edit"


def post(client: FlaskClient, user: User, **data: str):
    fields = {"name": user.name, "email": user.email, "role": user.role.value} | data
    return client.post(url(user), data=fields | {"csrf_token": csrf_token(client, url(user))})


# --- service ---


def test_update_changes_the_fields_and_logs_their_names_only(admin: User, bob: User):
    with capture_logs() as logs:
        changed = update_user(bob, " Bob ", "Robert@Example.com", Role.ADMIN, admin=admin)
    assert changed == ["email", "role"]
    assert (bob.name, bob.email, bob.role) == ("bob", "robert@example.com", Role.ADMIN)
    assert logs == [
        {
            "event": "user_updated",
            "admin_id": admin.id,
            "user_id": bob.id,
            "fields": ["email", "role"],
            "log_level": "info",
        }
    ]


def test_update_without_changes_is_not_logged(admin: User, bob: User):
    with capture_logs() as logs:
        assert update_user(bob, "bob", "bob@example.com", Role.USER, admin=admin) == []
    assert logs == []


@pytest.mark.parametrize(
    ("name", "email", "field"), [("root", "bob@example.com", "name"), ("bob", "root@example.com", "email")]
)
def test_taken_login_or_email_is_refused(admin: User, bob: User, name: str, email: str, field: str):
    with pytest.raises(UserError) as error:
        update_user(bob, name, email, Role.USER, admin=admin)
    assert error.value.field == field
    db.session.rollback()
    assert (bob.name, bob.email) == ("bob", "bob@example.com")


def test_login_of_a_deleted_user_is_free(admin: User, bob: User):
    ann = User(name="ann", email="ann@example.com")
    db.session.add(ann)
    db.session.commit()
    delete_user(ann, admin)
    update_user(bob, "ann", "ann@example.com", Role.USER, admin=admin)
    assert bob.name == "ann"


def test_admin_cannot_change_their_own_role(admin: User):
    with pytest.raises(UserError) as error:
        update_user(admin, "root", "root@example.com", Role.USER, admin=admin)
    assert error.value.field == "role"
    db.session.rollback()
    assert admin.role is Role.ADMIN


def test_admin_can_change_their_own_login_and_email(admin: User):
    assert update_user(admin, "boss", "boss@example.com", Role.ADMIN, admin=admin) == ["name", "email"]


def test_invalid_login_is_refused(admin: User, bob: User):
    with pytest.raises(UserError):
        update_user(bob, "b", "bob@example.com", Role.USER, admin=admin)


# --- access ---


def test_edit_needs_sign_in(client: FlaskClient, bob: User):
    response = client.get(url(bob))
    assert response.status_code == 302
    assert response.headers["Location"] == f"/login?next=%2Fusers%2F{bob.id}%2Fedit"


def test_edit_is_forbidden_to_users(client: FlaskClient, user: User):
    sign_in(client)
    assert client.get(url(user)).status_code == 403


def test_deleted_or_unknown_user_is_not_found(admin_client: FlaskClient, admin: User, bob: User):
    delete_user(bob, admin)
    assert admin_client.get(url(bob)).status_code == 404
    assert admin_client.get("/users/999/edit").status_code == 404


def test_user_page_links_to_the_form(admin_client: FlaskClient, bob: User):
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(rf'<a href="/users/{bob.id}/edit"[^>]*>.*?Редагувати', html, re.DOTALL)


# --- form ---


def test_form_shows_the_current_values(admin_client: FlaskClient, admin: User, bob: User):
    bob.role = Role.ADMIN
    db.session.commit()
    html = admin_client.get(url(bob)).get_data(as_text=True)
    assert re.search(rf'<form method="post" action="/users/{bob.id}/edit"', html)
    assert re.search(r'<input[^>]*name="name"[^>]*value="bob"', html)
    assert re.search(r'<input[^>]*name="email"[^>]*value="bob@example.com"', html)
    assert '<option selected value="admin">Адміністратор</option>' in html


def test_saved_changes_lead_back_to_the_user_page(admin_client: FlaskClient, bob: User):
    response = post(admin_client, bob, name="robert", role="admin")
    assert response.status_code == 303
    assert response.headers["Location"] == f"/users/{bob.id}"
    assert (bob.name, bob.role) == ("robert", Role.ADMIN)
    page = VisibleText.of(admin_client.get(f"/users/{bob.id}").get_data(as_text=True))
    assert "Зміни збережено" in page


@pytest.mark.parametrize(
    ("data", "field", "error"),
    [
        ({"name": "root"}, "name", "Цей логін уже зайнятий."),
        ({"email": "root@example.com"}, "email", "Цей email уже зайнятий."),
        ({"name": "b"}, "name", "Від 3 до 32 символів: латинські літери, цифри, крапка, _ і -."),
        ({"email": ""}, "email", "Введіть email."),
    ],
)
def test_invalid_data_shows_the_form_again(
    admin_client: FlaskClient, bob: User, data: dict[str, str], field: str, error: str
):
    response = post(admin_client, bob, **data)
    assert response.status_code == 200
    assert field_errors(response.get_data(as_text=True), field) == [error]
    db.session.refresh(bob)
    assert (bob.name, bob.email) == ("bob", "bob@example.com")


def test_own_form_has_no_role_field(admin_client: FlaskClient, admin: User):
    html = admin_client.get(url(admin)).get_data(as_text=True)
    assert 'name="role"' not in html
    assert "Свою роль змінити не можна" in VisibleText.of(html)


def test_own_role_stays_whatever_is_posted(admin_client: FlaskClient, admin: User):
    response = post(admin_client, admin, name="boss", role="user")
    assert response.status_code == 303
    assert (admin.name, admin.role) == ("boss", Role.ADMIN)


def test_form_needs_the_csrf_token(admin_client: FlaskClient, bob: User):
    assert (
        admin_client.post(url(bob), data={"name": "x.y.z", "email": "bob@example.com", "role": "user"}).status_code
        == 400
    )
