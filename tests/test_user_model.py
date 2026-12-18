"""User model: identity fields, passwords, account state, sessions."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Enum
from sqlalchemy.exc import IntegrityError, StatementError

from app.extensions import db
from app.models import Role, User
from app.models.user import UserStatus, load_user

pytestmark = pytest.mark.usefixtures("database")

PASSWORD = "correct horse battery"


def make_user(name: str = "ann", email: str = "ann@example.com", **kwargs) -> User:
    user = User(name=name, email=email, **kwargs)
    db.session.add(user)
    db.session.commit()
    return user


# --- base model ---


def test_every_model_gets_id_and_utc_timestamps():
    user = make_user()
    assert isinstance(user.id, int)
    assert user.created_at.tzinfo is not None
    assert user.created_at.utcoffset() == timedelta(0)
    assert user.updated_at >= user.created_at


def test_updated_at_changes_on_update():
    user = make_user()
    before = user.updated_at
    user.is_blocked = True
    db.session.commit()
    assert user.updated_at > before


# --- name and email ---


def test_name_and_email_are_stored_lowercase():
    user = make_user(name="Ann.Smith", email="Ann@Example.COM")
    assert (user.name, user.email) == ("ann.smith", "ann@example.com")


@pytest.mark.parametrize("name", ["ab", "a" * 33, "ann@home", "ann smith", "анна", ""])
def test_invalid_names_are_rejected(name: str):
    with pytest.raises(ValueError):
        User(name=name, email="ann@example.com")


def test_email_must_contain_at():
    with pytest.raises(ValueError):
        User(name="ann", email="not-an-email")


@pytest.mark.parametrize("field", ["name", "email"])
def test_name_and_email_are_unique_ignoring_case(field: str):
    make_user()
    duplicate = {"name": "bob", "email": "bob@example.com"} | {field: "ANN" if field == "name" else "ANN@example.com"}
    db.session.add(User(**duplicate))
    with pytest.raises(IntegrityError):
        db.session.commit()


# --- roles ---


def test_default_role_is_user():
    assert make_user().role is Role.USER
    assert make_user("adm", "adm@example.com", role=Role.ADMIN).role is Role.ADMIN


# --- passwords ---


def test_new_user_has_no_password_and_is_not_activated():
    user = make_user()
    assert user.password_hash is None
    assert not user.is_activated
    assert not user.check_password("anything")


def test_password_is_stored_as_argon2id_hash():
    user = make_user()
    user.set_password(PASSWORD)
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert PASSWORD not in user.password_hash
    assert user.is_activated


def test_check_password():
    user = make_user()
    user.set_password(PASSWORD)
    assert user.check_password(PASSWORD)
    assert not user.check_password(PASSWORD + "x")
    assert not user.check_password("")


@pytest.mark.parametrize("password", ["", "x" * 129])
def test_empty_or_too_long_password_is_rejected(password: str):
    with pytest.raises(ValueError):
        make_user().set_password(password)


def test_longest_password_is_accepted():
    user = make_user()
    user.set_password("x" * 128)
    assert user.check_password("x" * 128)


def test_database_refuses_empty_password_hash():
    db.session.add(User(name="ann", email="ann@example.com", password_hash=""))
    with pytest.raises(IntegrityError):
        db.session.commit()


def test_outdated_hash_is_upgraded_on_successful_check():
    from argon2 import PasswordHasher

    user = make_user()
    user.password_hash = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PASSWORD)
    old = user.password_hash
    assert user.check_password(PASSWORD)
    assert user.password_hash != old
    assert user.check_password(PASSWORD)


# --- account state and sessions ---


def test_only_activated_and_unblocked_users_are_active():
    user = make_user()
    assert not user.is_active  # no password yet
    user.set_password(PASSWORD)
    assert user.is_active
    user.is_blocked = True
    assert not user.is_active


def test_status_shows_the_most_important_state():
    user = make_user()
    assert user.status == UserStatus.NOT_ACTIVATED
    user.set_password(PASSWORD)
    assert user.status == UserStatus.ACTIVE
    user.password_reset_requested_at = datetime.now(UTC)
    assert user.status == UserStatus.RESET_REQUESTED
    user.is_blocked = True
    assert user.status == UserStatus.BLOCKED


def test_blocked_beats_not_activated():
    user = make_user()
    user.is_blocked = True
    assert user.status == UserStatus.BLOCKED


def test_session_id_includes_session_version():
    user = make_user()
    assert user.get_id() == f"{user.id}:1"


def test_ending_all_sessions_invalidates_old_session_ids(app):
    user = make_user()
    user.set_password(PASSWORD)
    db.session.commit()
    old_id = user.get_id()
    assert load_user(old_id) == user
    user.end_all_sessions()
    db.session.commit()
    assert load_user(old_id) is None
    assert load_user(user.get_id()) == user


@pytest.mark.parametrize("session_id", ["", "abc", "1", "1:x", "999:1"])
def test_malformed_or_unknown_session_ids_load_nobody(session_id: str):
    make_user()
    assert load_user(session_id) is None


def test_login_and_failure_counters_start_empty():
    user = make_user()
    assert user.failed_logins == 0
    assert user.last_failed_login_at is None
    assert user.last_login_at is None
    assert user.password_reset_requested_at is None
    assert user.created_at <= datetime.now(UTC)


# --- base model helpers ---


def test_get_returns_the_record_or_none():
    user = make_user()
    assert User.get(user.id) is user
    assert User.get(user.id + 1) is None


def test_count_counts_records_of_the_model():
    assert User.count() == 0
    make_user()
    make_user("bob", "bob@example.com")
    assert User.count() == 2


def test_role_has_no_database_constraint():
    """A new Role member must not need a migration (decision 2026-12-16)."""
    table = User.metadata.tables["users"]
    constraints = {c.name for c in table.constraints}
    assert "ck_users_role" not in constraints
    role_type = table.c.role.type
    assert isinstance(role_type, Enum)
    assert role_type.length == 16
    assert not role_type.native_enum


def test_unknown_role_is_rejected_by_the_application():
    db.session.add(User(name="ann", email="ann@example.com", role="superuser"))  # pyright: ignore[reportArgumentType]
    with pytest.raises(StatementError):
        db.session.commit()
