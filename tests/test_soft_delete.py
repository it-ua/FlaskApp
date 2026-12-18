"""Soft delete: a deleted user disappears everywhere, frees the login and email, and can be restored."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from structlog.testing import capture_logs

from app.extensions import db
from app.models import Role, Token, TokenPurpose, User
from app.models.user import include_deleted, load_user
from app.services.auth import LoginResult, authenticate, link_user
from app.services.user import (
    UserError,
    create_user,
    delete_user,
    deleted_user,
    find_by_login,
    restore_user,
    user_counts,
)
from tests.conftest import PASSWORD

pytestmark = pytest.mark.usefixtures("database")


def add(name: str, role: Role = Role.USER) -> User:
    user = User(name=name, email=f"{name}@example.com", role=role)
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture
def admin() -> User:
    return add("root", Role.ADMIN)


# --- hidden everywhere ---


def test_deleted_user_is_left_out_of_queries(admin: User):
    delete_user(add("ann"), admin)
    db.session.expunge_all()  # no objects left in the session: everything comes from queries
    assert db.session.scalars(select(User.name)).all() == ["root"]
    assert db.session.scalar(select(func.count()).select_from(User)) == 1
    assert user_counts().total == 1
    assert find_by_login("ann") is None


def test_deleted_users_are_seen_only_on_request(admin: User):
    user_id = add("ann").id
    delete_user(db.session.get_one(User, user_id), admin)
    db.session.expunge_all()
    assert db.session.get(User, user_id) is None
    assert deleted_user(user_id) is not None
    names = db.session.scalars(select(User.name).execution_options(include_deleted=True)).all()
    assert sorted(names) == ["ann", "root"]


def test_deleted_user_cannot_sign_in_or_use_a_session_or_link(admin: User):
    ann = add("ann")
    raw = Token.issue(ann, TokenPurpose.PASSWORD_RESET)
    db.session.commit()
    session_id = ann.get_id()
    delete_user(ann, admin)
    assert not ann.is_active
    assert authenticate("ann", PASSWORD).result is LoginResult.UNKNOWN
    assert load_user(session_id) is None
    assert link_user(raw, TokenPurpose.PASSWORD_RESET) is None


# --- login and email ---


def test_login_and_email_are_free_after_deletion(admin: User):
    delete_user(add("ann"), admin)
    user, _ = create_user("ann", "ann@example.com")
    assert user.id is not None


def test_login_and_email_stay_unique_among_present_users():
    add("ann")
    db.session.add(User(name="ann", email="other@example.com"))
    with pytest.raises(IntegrityError):
        db.session.commit()


def test_deleted_values_are_kept(admin: User):
    user_id = add("ann").id
    delete_user(db.session.get_one(User, user_id), admin)
    user = deleted_user(user_id)
    assert user is not None
    assert (user.name, user.email) == ("ann", "ann@example.com")
    assert user.deleted_at is not None


# --- rules ---


def test_admin_cannot_delete_themselves(admin: User):
    with pytest.raises(UserError):
        delete_user(admin, admin)
    assert admin.deleted_at is None


def test_restore_brings_the_user_back(admin: User):
    user_id = add("ann").id
    delete_user(db.session.get_one(User, user_id), admin)
    restored = restore_user(user_id, admin)
    assert restored.deleted_at is None
    assert find_by_login("ann") is restored


def test_restore_fails_when_the_login_or_email_is_taken(admin: User):
    user_id = add("ann").id
    delete_user(db.session.get_one(User, user_id), admin)
    create_user("ann", "new@example.com")
    with pytest.raises(UserError):
        restore_user(user_id, admin)
    assert deleted_user(user_id) is not None


def test_restore_of_a_present_user_is_an_error(admin: User):
    with pytest.raises(UserError):
        restore_user(add("ann").id, admin)


# --- log ---


def test_deletion_and_restore_are_logged_with_ids_only(admin: User):
    user_id = add("ann").id
    with capture_logs() as logs:
        delete_user(db.session.get_one(User, user_id), admin)
        restore_user(user_id, admin)
    events = [(log["event"], log["admin_id"], log["user_id"]) for log in logs]
    assert events == [("user_deleted", admin.id, user_id), ("user_restored", admin.id, user_id)]
    assert "ann" not in str(logs)


def test_include_deleted_covers_a_whole_block_and_ends_with_it(admin: User):
    delete_user(add("ann"), admin)
    with include_deleted():
        assert db.session.scalar(select(func.count()).select_from(select(User).subquery())) == 2
    assert db.session.scalar(select(func.count()).select_from(select(User).subquery())) == 1
