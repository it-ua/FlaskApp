"""Deleting with a confirmation page, the list of deleted users, restoring."""

import re
from datetime import UTC, datetime

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import Role, User
from app.schemas.user import UserListQuery
from app.services.user import create_user, delete_user, list_users
from tests.conftest import PASSWORD, csrf_token, sign_in
from tests.test_user_views import VisibleText, rows


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


def add(name: str, role: Role = Role.USER) -> User:
    user = User(name=name, email=f"{name}@example.com", role=role)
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


def post(client: FlaskClient, url: str):
    return client.post(url, data={"csrf_token": csrf_token(client, "/")})


def text(client: FlaskClient, url: str) -> str:
    return VisibleText.of(client.get(url).get_data(as_text=True))


# --- service ---


def test_list_of_deleted_users_counts_only_them(admin: User):
    for name in ("ann", "bob", "cid"):
        delete_user(add(name), admin)
    add("dan")
    page = list_users(UserListQuery(), per_page=2, deleted=True)
    assert page.total == 3
    assert [user.name for user in page] == ["ann", "bob"]
    assert list_users(UserListQuery(), per_page=10).total == 2


# --- access ---


@pytest.mark.parametrize("path", ["/users/deleted", "/users/{id}/delete"])
def test_pages_need_sign_in_and_admins(client: FlaskClient, user: User, path: str):
    url = path.format(id=user.id)
    assert client.get(url).status_code == 302
    sign_in(client)
    assert client.get(url).status_code == 403


@pytest.mark.parametrize("action", ["delete", "restore"])
def test_actions_are_forbidden_to_users(client: FlaskClient, user: User, bob: User, action: str):
    sign_in(client)
    assert post(client, f"/users/{bob.id}/{action}").status_code == 403


@pytest.mark.parametrize("action", ["delete", "restore"])
def test_actions_need_the_csrf_token(admin_client: FlaskClient, bob: User, action: str):
    assert admin_client.post(f"/users/{bob.id}/{action}").status_code == 400


# --- deleting ---


def test_user_page_offers_deletion(admin_client: FlaskClient, bob: User):
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(rf'<a href="/users/{bob.id}/delete"[^>]*>.*?Видалити', html, re.DOTALL)


def test_own_page_offers_no_deletion(admin_client: FlaskClient, admin: User):
    assert f"/users/{admin.id}/delete" not in admin_client.get(f"/users/{admin.id}").get_data(as_text=True)


def test_deletion_asks_for_confirmation_without_javascript(admin_client: FlaskClient, bob: User):
    html = admin_client.get(f"/users/{bob.id}/delete").get_data(as_text=True)
    assert "Видалити користувача bob?" in VisibleText.of(html)
    assert re.search(rf'<form method="post" action="/users/{bob.id}/delete"', html)
    assert re.search(rf'<a href="/users/{bob.id}"[^>]*>Скасувати</a>', html)
    assert bob.deleted_at is None, "showing the page changes nothing"


def test_confirmed_deletion_leads_to_the_list(admin_client: FlaskClient, bob: User):
    response = post(admin_client, f"/users/{bob.id}/delete")
    assert response.status_code == 303
    assert response.headers["Location"] == "/users"
    assert bob.deleted_at is not None
    page = text(admin_client, "/users")
    assert "Користувача bob видалено." in page
    assert all("bob" not in row for row in rows(admin_client))


def test_admin_cannot_delete_themselves(admin_client: FlaskClient, admin: User):
    response = admin_client.get(f"/users/{admin.id}/delete")
    assert response.status_code == 303
    assert "Себе видалити не можна." in text(admin_client, f"/users/{admin.id}")
    response = post(admin_client, f"/users/{admin.id}/delete")
    assert response.status_code == 303
    assert admin.deleted_at is None


def test_deleting_a_deleted_user_is_not_found(admin_client: FlaskClient, admin: User, bob: User):
    delete_user(bob, admin)
    assert admin_client.get(f"/users/{bob.id}/delete").status_code == 404
    assert post(admin_client, f"/users/{bob.id}/delete").status_code == 404


# --- list of deleted users ---


def test_tabs_switch_between_present_and_deleted_users(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    assert re.search(r'<a href="/users"[^>]*aria-current="page"[^>]*>Усі</a>', html)
    assert re.search(r'<a href="/users/deleted"[^>]*>Видалені</a>', html)
    html = admin_client.get("/users/deleted").get_data(as_text=True)
    assert re.search(r'<a href="/users/deleted"[^>]*aria-current="page"[^>]*>Видалені</a>', html)


def test_deleted_list_shows_when_and_offers_restore(admin_client: FlaskClient, admin: User, bob: User):
    delete_user(bob, admin)
    bob.deleted_at = datetime(2026, 7, 1, 9, 5, tzinfo=UTC)
    db.session.commit()
    html = admin_client.get("/users/deleted").get_data(as_text=True)
    headers = [VisibleText.of(h) for h in re.findall(r"<th[^>]*>(.*?)</th>", html, re.DOTALL)]
    assert headers == ["Користувач", "Роль", "Видалено", "Дії"]
    assert rows(admin_client, "/users/deleted") == ["bob bob@example.com Користувач 01.07.2026 12:05 Відновити"]
    assert re.search(rf'<form method="post" action="/users/{bob.id}/restore"', html)
    assert f'href="/users/{bob.id}"' not in html, "a deleted user has no page"


def test_deleted_list_is_searched_by_itself(admin_client: FlaskClient, admin: User):
    for name in ("bob", "bobby"):
        delete_user(add(name), admin)
    html = admin_client.get("/users/deleted?q=bobby").get_data(as_text=True)
    assert [row.split()[0] for row in rows(admin_client, "/users/deleted?q=bobby")] == ["bobby"]
    field = re.search(r'<input[^>]*name="q"[^>]*>', html)
    assert field
    assert 'hx-get="/users/deleted"' in field.group(0)
    assert re.search(r'<form method="get" action="/users/deleted"', html)


def test_empty_deleted_list(admin_client: FlaskClient):
    assert "Видалених користувачів немає" in text(admin_client, "/users/deleted")


def test_bad_query_of_the_deleted_list(admin_client: FlaskClient):
    assert admin_client.get("/users/deleted?page=0").status_code == 400


# --- restoring ---


def test_restore_brings_the_user_back(admin_client: FlaskClient, admin: User, bob: User):
    delete_user(bob, admin)
    response = post(admin_client, f"/users/{bob.id}/restore")
    assert response.status_code == 303
    assert response.headers["Location"] == f"/users/{bob.id}"
    assert "Користувача відновлено." in text(admin_client, f"/users/{bob.id}")


def test_restore_with_a_taken_login_explains_why(admin_client: FlaskClient, admin: User, bob: User):
    delete_user(bob, admin)
    create_user("bob", "new@example.com")
    response = post(admin_client, f"/users/{bob.id}/restore")
    assert response.status_code == 303
    assert response.headers["Location"] == "/users/deleted"
    assert "Не вдалося відновити bob: логін або email уже зайнятий." in text(admin_client, "/users/deleted")


def test_restore_of_a_present_user_is_not_found(admin_client: FlaskClient, bob: User):
    assert post(admin_client, f"/users/{bob.id}/restore").status_code == 404
