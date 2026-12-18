"""Dashboard on the home page: account counts and lists for administrators, the own account for users."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from flask import Flask
from flask.testing import FlaskClient

from app.extensions import db
from app.models import Role, User
from app.services.user import UserCounts, pending_invitations, recent_sign_ins, reset_requests, user_counts
from tests.conftest import PASSWORD, sign_in

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def add(name: str, *, activated: bool = True, **fields: object) -> User:
    user = User(name=name, email=f"{name}@example.com", **fields)
    if activated:
        user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


# --- service ---


@pytest.mark.usefixtures("database")
def test_counts_split_every_account_into_one_group():
    add("active1", last_login_at=NOW - timedelta(days=3))
    add("active2", last_login_at=NOW - timedelta(days=40))
    add("forgot", password_reset_requested_at=NOW)  # still signs in: counted as active
    add("invited", activated=False)
    add("blocked", is_blocked=True)
    add("blocked-invited", activated=False, is_blocked=True)
    counts = user_counts(now=NOW)
    assert counts == UserCounts(total=6, active=3, signed_in_30_days=1, not_activated=1, blocked=2, reset_requested=1)
    assert counts.active + counts.not_activated + counts.blocked == counts.total


@pytest.mark.usefixtures("database")
def test_reset_requests_newest_first_without_blocked():
    add("old", password_reset_requested_at=NOW - timedelta(hours=5))
    add("new", password_reset_requested_at=NOW - timedelta(hours=1))
    add("blocked", password_reset_requested_at=NOW, is_blocked=True)
    add("other")
    assert [user.name for user in reset_requests(limit=5)] == ["new", "old"]


@pytest.mark.usefixtures("database")
def test_pending_invitations_newest_first_without_blocked():
    add("first", activated=False, created_at=NOW - timedelta(days=2))
    add("second", activated=False, created_at=NOW - timedelta(days=1))
    add("blocked", activated=False, is_blocked=True)
    add("active")
    assert [user.name for user in pending_invitations(limit=5)] == ["second", "first"]


@pytest.mark.usefixtures("database")
def test_recent_sign_ins_latest_first_and_limited():
    for days in range(1, 8):
        add(f"user{days}", last_login_at=NOW - timedelta(days=days))
    add("never")
    assert [user.name for user in recent_sign_ins(limit=3)] == ["user1", "user2", "user3"]


# --- page ---


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def admin_client(client: FlaskClient, database: None) -> FlaskClient:
    add("root", role=Role.ADMIN)
    sign_in(client, "root")
    return client


def text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def test_admin_sees_account_counts(admin_client: FlaskClient):
    add("invited", activated=False)
    add("blocked", is_blocked=True)
    page = text(admin_client.get("/").get_data(as_text=True))
    for card in ("Усього користувачів 3", "Активні 1", "Чекають активації 1", "Заблоковані 1"):
        assert card in page
    assert "Входили за 30 днів: 1" in page


def test_admin_sees_who_needs_attention(admin_client: FlaskClient):
    add("forgot", password_reset_requested_at=NOW)
    add("invited", activated=False)
    page = text(admin_client.get("/").get_data(as_text=True))
    assert re.search(r"Просили новий пароль 1 .*forgot", page)
    assert re.search(r"Не активували запрошення 1 .*invited", page)
    assert re.search(r"Нещодавні входи .*root", page)


def test_empty_lists_say_so(admin_client: FlaskClient):
    page = text(admin_client.get("/").get_data(as_text=True))
    assert "Запитів немає" in page
    assert "Усі запрошення прийнято" in page


def test_user_sees_only_the_own_account(client: FlaskClient, user: User):
    sign_in(client, user.name)
    page = text(client.get("/").get_data(as_text=True))
    assert "Ваш акаунт" in page
    assert "ann@example.com" in page
    assert "Усього користувачів" not in page
    assert 'href="/account/password"' in client.get("/").get_data(as_text=True)


def test_names_link_to_the_user_pages(admin_client: FlaskClient):
    forgot = add("forgot", password_reset_requested_at=NOW)
    html = admin_client.get("/").get_data(as_text=True)
    assert re.search(rf'<a href="/users/{forgot.id}"[^>]*>forgot</a>', html)
