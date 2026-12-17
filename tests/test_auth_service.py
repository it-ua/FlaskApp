"""Sign-in service: password check, growing pause after failures, equal timing."""

from datetime import UTC, datetime, timedelta

import pytest

from app.extensions import db
from app.models import User
from app.models.user import password_hasher
from app.services.auth import LoginResult, authenticate, login_pause

pytestmark = pytest.mark.usefixtures("database")

PASSWORD = "correct horse battery"


@pytest.fixture
def user() -> User:
    user = User(name="ann", email="ann@example.com")
    user.set_password(PASSWORD)
    db.session.add(user)
    db.session.commit()
    return user


class SpyHasher:
    """Records the hashes passed to argon2 verify: every attempt must cost one verification."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def verify(self, hash: str, password: str) -> bool:
        self.calls.append(hash)
        return password_hasher.verify(hash, password)

    def __getattr__(self, name: str):
        return getattr(password_hasher, name)


@pytest.fixture
def verify_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    spy = SpyHasher()
    monkeypatch.setattr("app.models.user.password_hasher", spy)
    monkeypatch.setattr("app.services.auth.password_hasher", spy)
    return spy.calls


def fail(times: int) -> None:
    for _ in range(times):
        assert authenticate("ann", "wrong").user is None


def pass_time(user: User, delta: timedelta) -> None:
    assert user.last_failed_login_at is not None
    user.last_failed_login_at -= delta
    db.session.commit()


# --- pause schedule ---


@pytest.mark.parametrize(
    ("failed", "pause"),
    [
        (0, timedelta(0)),
        (4, timedelta(0)),
        (5, timedelta(seconds=30)),
        (6, timedelta(minutes=1)),
        (7, timedelta(minutes=2)),
        (9, timedelta(minutes=5)),
        (10, timedelta(minutes=5)),
        (1000, timedelta(minutes=5)),
    ],
)
def test_pause_grows_and_is_capped(failed: int, pause: timedelta):
    assert login_pause(failed) == pause


# --- success ---


@pytest.mark.parametrize("login", ["ann", "ANN", "ann@example.com", " Ann@Example.com "])
def test_correct_password_signs_in_by_name_or_email(user: User, login: str):
    attempt = authenticate(login, PASSWORD)
    assert attempt.user is user
    assert attempt.outcome is LoginResult.OK


def test_success_records_time_and_resets_failures(user: User):
    fail(3)
    before = datetime.now(UTC)
    authenticate("ann", PASSWORD)
    assert user.failed_logins == 0
    assert user.last_failed_login_at is None
    assert user.last_login_at is not None
    assert user.last_login_at >= before


# --- failures ---


def test_wrong_password_is_counted(user: User):
    attempt = authenticate("ann", "wrong")
    assert (attempt.user, attempt.outcome) == (None, LoginResult.WRONG_PASSWORD)
    assert attempt.login == "ann"
    assert user.failed_logins == 1
    assert user.last_failed_login_at is not None


def test_unknown_login_costs_one_verification(verify_calls: list[str]):
    attempt = authenticate("nobody", PASSWORD)
    assert (attempt.user, attempt.outcome) == (None, LoginResult.UNKNOWN)
    assert len(verify_calls) == 1


def test_user_without_password_cannot_sign_in(verify_calls: list[str]):
    db.session.add(User(name="bob", email="bob@example.com"))
    db.session.commit()
    attempt = authenticate("bob", "")
    assert (attempt.user, attempt.outcome) == (None, LoginResult.NOT_ACTIVATED)
    assert len(verify_calls) == 1


def test_blocked_user_cannot_sign_in(user: User, verify_calls: list[str]):
    user.is_blocked = True
    db.session.commit()
    attempt = authenticate("ann", PASSWORD)
    assert (attempt.user, attempt.outcome) == (None, LoginResult.BLOCKED)
    assert len(verify_calls) == 1


# --- pause ---


def test_five_failures_are_free(user: User):
    fail(4)
    assert authenticate("ann", PASSWORD).outcome is LoginResult.OK


def test_after_five_failures_even_correct_password_waits(user: User, verify_calls: list[str]):
    fail(5)
    verify_calls.clear()
    attempt = authenticate("ann", PASSWORD)
    assert (attempt.user, attempt.outcome) == (None, LoginResult.PAUSED)
    assert user.password_hash not in verify_calls, "the real password must not be checked during the pause"
    assert len(verify_calls) == 1
    assert user.failed_logins == 5, "attempts during the pause are not counted"


def test_sign_in_works_again_after_the_pause(user: User):
    fail(5)
    pass_time(user, timedelta(seconds=31))
    assert authenticate("ann", PASSWORD).outcome is LoginResult.OK


def test_pause_never_exceeds_fifteen_minutes(user: User):
    user.failed_logins = 100
    user.last_failed_login_at = datetime.now(UTC) - timedelta(minutes=15, seconds=1)
    db.session.commit()
    assert authenticate("ann", PASSWORD).outcome is LoginResult.OK
