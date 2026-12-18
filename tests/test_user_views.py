"""User list page: administrators only, table, search, pages, local time."""

import re
from datetime import UTC, datetime
from html.parser import HTMLParser

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import Role, User
from app.services.user import delete_user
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


# --- table ---


@pytest.fixture
def admin_client(client: FlaskClient, admin: User) -> FlaskClient:
    sign_in(client, admin.name)
    return client


def add_user(name: str, **fields: object) -> User:
    user = User(name=name, email=f"{name}@example.com", **fields)
    db.session.add(user)
    db.session.commit()
    return user


class VisibleText(HTMLParser):
    """Text a screen reader gets: aria-hidden parts (avatars, icons) left out."""

    VOID = frozenset({"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "use", "wbr"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.stack: list[bool] = []  # hidden or not, per open element

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.VOID:
            self.stack.append(any(self.stack) or ("aria-hidden", "true") in attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag not in self.VOID and self.stack:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if not any(self.stack):
            self.parts.append(data)

    @classmethod
    def of(cls, html: str) -> str:
        parser = cls()
        parser.feed(html)
        return " ".join(" ".join(parser.parts).split())


def rows(client: FlaskClient, url: str = "/users") -> list[str]:
    """Visible text of the table body rows."""
    html = client.get(url).get_data(as_text=True)
    body = re.search(r"<tbody>(.*?)</tbody>", html, re.DOTALL)
    assert body, "no table body"
    return [VisibleText.of(row) for row in re.findall(r"<tr.*?</tr>", body.group(1), re.DOTALL)]


def test_table_shows_user_with_email_role_status_and_last_login(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    headers = [VisibleText.of(h) for h in re.findall(r"<th[^>]*>(.*?)</th>", html, re.DOTALL)]
    assert headers == ["Користувач", "Роль", "Стан", "Останній вхід"]
    # The administrator signed in just now
    assert rows(admin_client)[0].startswith("root root@example.com Адміністратор Активний ")


def test_rows_start_with_an_avatar(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    assert re.search(
        r'<td[^>]*>\s*<div class="flex[^"]*">\s*<div class="avatar[^"]*" aria-hidden="true">.*?RO', html, re.DOTALL
    )


def test_narrow_screens_hide_role_and_last_login(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    classes = re.findall(r'<th(?: class="([^"]*)")?>', html)
    assert classes == ["", "hidden sm:table-cell", "", "hidden md:table-cell"]


def test_summary_shows_the_rows_on_this_page(admin_client: FlaskClient, app: Flask):
    app.config["ITEMS_PER_PAGE"] = 2
    for name in ("bob1", "bob2", "bob3", "bob4", "bob5"):
        add_user(name)
    html = admin_client.get("/users?q=bob&page=2").get_data(as_text=True)
    assert "Показано 3–4 з 5" in VisibleText.of(html)


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({}, "Не активований"),
        ({"is_blocked": True}, "Заблокований"),
        ({"password_hash": "x", "password_reset_requested_at": datetime(2026, 7, 1, tzinfo=UTC)}, "Забув пароль"),
    ],
)
def test_status_badges(admin_client: FlaskClient, fields: dict[str, object], status: str):
    add_user("bob", **fields)
    assert rows(admin_client)[0] == f"bob bob@example.com Користувач {status} —"


def test_last_login_in_the_configured_time_zone(admin_client: FlaskClient, app: Flask):
    add_user("bob", password_hash="x", last_login_at=datetime(2026, 7, 1, 9, 5, tzinfo=UTC))
    assert rows(admin_client)[0].endswith("01.07.2026 12:05"), "Kyiv is UTC+3 in summer"
    app.config["TIMEZONE"] = "UTC"
    assert rows(admin_client)[0].endswith("01.07.2026 09:05")


# --- search ---


def test_search_filters_rows_and_keeps_the_query_in_the_field(admin_client: FlaskClient):
    add_user("bob")
    add_user("joanna")
    html = admin_client.get("/users?q=joan").get_data(as_text=True)
    assert re.search(r'<input[^>]*name="q"[^>]*value="joan"', html)
    assert [row.split()[0] for row in rows(admin_client, "/users?q=joan")] == ["joanna"]


def test_search_without_results(admin_client: FlaskClient):
    text = VisibleText.of(admin_client.get("/users?q=nobody").get_data(as_text=True))
    assert "Нікого не знайдено" in text
    assert "Спробуйте інший запит" in text


def test_search_works_without_javascript(admin_client: FlaskClient):
    html = admin_client.get("/users").get_data(as_text=True)
    assert re.search(r'<form[^>]*method="get"[^>]*action="/users"', html)


def test_search_updates_the_list_while_typing(admin_client: FlaskClient):
    """htmx 4 sends the field's own value with GET and pushes /users?q=... into history."""
    html = admin_client.get("/users").get_data(as_text=True)
    field = re.search(r'<input[^>]*name="q"[^>]*>', html)
    assert field
    for attribute in (
        'hx-get="/users"',
        'hx-trigger="input changed delay:300ms, search"',
        'hx-target="#user-list"',
        'hx-select="#user-list"',
        'hx-swap="outerHTML"',
        'hx-push-url="true"',
    ):
        assert attribute in field.group(0)
    assert html.count('id="user-list"') == 1


@pytest.mark.parametrize("header", ["HX-Request", "HX-History-Restore-Request"])
def test_htmx_requests_get_the_full_page(admin_client: FlaskClient, header: str):
    """hx-select picks the list; the back button needs the whole page (htmx 4 refetches it)."""
    html = admin_client.get("/users?q=root", headers={header: "true"}).get_data(as_text=True)
    assert "<html" in html
    assert 'id="user-list"' in html


# --- pages ---


def test_pages_keep_the_search(admin_client: FlaskClient, app: Flask):
    app.config["ITEMS_PER_PAGE"] = 2
    for name in ("bob1", "bob2", "bob3", "bob4", "bob5"):
        add_user(name)
    html = admin_client.get("/users?q=bob&page=2").get_data(as_text=True)
    assert [row.split()[0] for row in rows(admin_client, "/users?q=bob&page=2")] == ["bob3", "bob4"]
    nav = re.search(r'<nav aria-label="Сторінки"[^>]*>(.*?)</nav>', html, re.DOTALL)
    assert nav, "pagination must be a labelled <nav>"
    assert re.search(r'<a [^>]*href="/users\?q=bob&amp;page=3"', nav.group(1))
    assert re.search(r'aria-current="page"[^>]*>\s*2\s*<', nav.group(1))


def test_single_page_has_no_pagination(admin_client: FlaskClient):
    assert 'aria-label="Сторінки"' not in admin_client.get("/users").get_data(as_text=True)


def test_page_past_the_end_is_not_found(admin_client: FlaskClient):
    assert admin_client.get("/users?page=9").status_code == 404


@pytest.mark.parametrize("query", ["page=0", "page=two", f"q={'x' * 255}"])
def test_invalid_query_is_a_bad_request(admin_client: FlaskClient, query: str):
    response = admin_client.get(f"/users?{query}")
    assert response.status_code == 400
    assert "Некоректний запит" in response.get_data(as_text=True)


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
    assert '<main id="main"' in html, "error pages use a layout"


# --- user page ---


def test_user_page_needs_sign_in(client: FlaskClient, admin: User):
    response = client.get(f"/users/{admin.id}")
    assert response.status_code == 302
    assert response.headers["Location"] == f"/login?next=%2Fusers%2F{admin.id}"


def test_user_page_is_forbidden_to_users(client: FlaskClient, user: User):
    sign_in(client)
    assert client.get(f"/users/{user.id}").status_code == 403


def test_unknown_or_deleted_user_is_not_found(admin_client: FlaskClient, admin: User):
    bob = add_user("bob")
    delete_user(bob, admin)
    assert admin_client.get(f"/users/{bob.id}").status_code == 404
    assert admin_client.get("/users/999").status_code == 404


def test_user_page_shows_the_account(admin_client: FlaskClient):
    bob = add_user(
        "bob",
        password_hash="x",
        created_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        last_login_at=datetime(2026, 7, 1, 9, 5, tzinfo=UTC),
        failed_logins=3,
        password_reset_requested_at=datetime(2026, 7, 2, 10, 0, tzinfo=UTC),
    )
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(r"<h1[^>]*>bob</h1>", html)
    text = VisibleText.of(html)
    for detail in (
        "Логін bob",
        "Email bob@example.com",
        "Роль Користувач",
        "Стан Забув пароль",
        "Створено 01.06.2026 15:00",
        "Останній вхід 01.07.2026 12:05",
        "Невдалі спроби входу 3",
        "Запит нового пароля 02.07.2026 13:00",
    ):
        assert detail in text


def test_user_page_leads_back_to_the_list(admin_client: FlaskClient):
    bob = add_user("bob")
    html = admin_client.get(f"/users/{bob.id}").get_data(as_text=True)
    assert re.search(r'<nav[^>]*class="breadcrumbs[^"]*"[^>]*>.*?<a href="/users">Користувачі</a>', html, re.DOTALL)
    # The sidebar keeps the section highlighted; the page itself is not the list
    assert re.search(r'<a href="/users" class="menu-active[^"]*" aria-current="true"', html)


def test_rows_link_to_the_user_page(admin_client: FlaskClient):
    bob = add_user("bob")
    html = admin_client.get("/users?q=bob").get_data(as_text=True)
    assert re.search(rf'<a href="/users/{bob.id}"[^>]*>bob</a>', html)
