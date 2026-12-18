"""Sign-in: password check, growing pause after failures, equal timing. No request, flash or forms here."""

import hashlib
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from functools import cache

import structlog

from app.extensions import db
from app.models import Token, TokenPurpose, User
from app.models.base import utcnow
from app.models.user import password_hasher
from app.services.user import find_by_login

log = structlog.get_logger("app.auth")

FREE_FAILURES = 5
FIRST_PAUSE = timedelta(seconds=30)
MAX_PAUSE = timedelta(minutes=5)


class LoginResult(StrEnum):
    """Result of one sign-in attempt (not of sign-out): for the log only, the page shows one message for every failure."""

    OK = "ok"  # signed in
    UNKNOWN = "unknown"  # no such name or email, e.g. a typo "anm"
    NOT_ACTIVATED = "not_activated"  # invited, has not set a password yet
    BLOCKED = "blocked"  # blocked by an administrator
    PAUSED = "paused"  # too many failures, waiting; the password was not checked
    WRONG_PASSWORD = "wrong_password"  # user exists, password does not match


@dataclass(frozen=True)
class Attempt:
    login: str
    result: LoginResult
    user: User | None = None  # set only when signed in


def login_pause(failed_logins: int) -> timedelta:
    """No pause for the first failures, then doubling from FIRST_PAUSE up to MAX_PAUSE."""
    if failed_logins < FREE_FAILURES:
        return timedelta(0)
    exponent = min(failed_logins - FREE_FAILURES, 20)  # 2**20 * 30 s is far above the cap
    return min(FIRST_PAUSE * 2**exponent, MAX_PAUSE)


@cache
def _dummy_hash() -> str:
    return password_hasher.hash("dummy password for equal timing")


def _spend_verification_time() -> None:
    """The same argon2 work as a real check, so the response time does not reveal the account state."""
    password_hasher.verify(_dummy_hash(), "dummy password for equal timing")


def _is_paused(user: User) -> bool:
    pause = login_pause(user.failed_logins)
    return bool(pause) and user.last_failed_login_at is not None and utcnow() < user.last_failed_login_at + pause


def login_fields(login: str, user: User | None) -> dict[str, object]:
    """Log fields for a typed login. Only known names are written as typed."""
    if user is not None:
        return {"user_id": user.id, "login": user.name}
    # An unknown login may be a password typed into the wrong field: keep only a short hash
    return {"login_hash": hashlib.sha256(login.encode()).hexdigest()[:12]}


def _finish(login: str, outcome: LoginResult, user: User | None = None) -> Attempt:
    """Log the attempt and return it."""
    level = log.info if outcome is LoginResult.OK else log.warning
    level("sign_in", outcome=outcome.value, **login_fields(login, user))
    return Attempt(login, outcome, user if outcome is LoginResult.OK else None)


def authenticate(login: str, password: str) -> Attempt:
    login = login.strip().lower()
    user = find_by_login(login)
    if user is None:
        _spend_verification_time()
        return _finish(login, LoginResult.UNKNOWN)
    if not user.is_activated:
        _spend_verification_time()
        return _finish(login, LoginResult.NOT_ACTIVATED, user)
    if user.is_blocked:
        _spend_verification_time()
        return _finish(login, LoginResult.BLOCKED, user)
    if _is_paused(user):
        _spend_verification_time()
        return _finish(login, LoginResult.PAUSED, user)
    if not user.check_password(password):
        user.failed_logins += 1
        user.last_failed_login_at = utcnow()
        db.session.commit()
        return _finish(login, LoginResult.WRONG_PASSWORD, user)
    user.failed_logins = 0
    user.last_failed_login_at = None
    user.last_login_at = utcnow()
    db.session.commit()
    return _finish(login, LoginResult.OK, user)


def link_user(raw: str, purpose: TokenPurpose) -> User | None:
    """Whose link it is, if it is still valid; the token stays unused."""
    token = Token.find(raw, purpose)
    return token.user if token is not None else None


def set_password_from_link(raw: str, purpose: TokenPurpose, password: str) -> User | None:
    """Use the link once and set the password; every session of the user ends. None if the link is invalid."""
    user = Token.consume(raw, purpose)
    if user is None:
        return None
    user.set_password(password)
    user.end_all_sessions()
    user.failed_logins = 0
    user.last_failed_login_at = None
    user.password_reset_requested_at = None
    db.session.commit()
    log.info("password_set", user_id=user.id, purpose=purpose.value)
    return user


def request_password_reset(login: str) -> None:
    """«Забув пароль»: mark the request for the administrator. The password, tokens and sessions stay as they are.

    The caller answers the same whether the user exists or not.
    """
    login = login.strip().lower()
    user = find_by_login(login)
    if user is not None:
        user.password_reset_requested_at = utcnow()
        db.session.commit()
    log.info("password_reset_requested", **login_fields(login, user))


def change_password(user: User, current: str, new: str) -> LoginResult:
    """Change one's own password. A wrong current password counts as a failed sign-in, with the same pause.

    On success every session of the user ends; the caller signs the current one in again.
    """
    if _is_paused(user):
        _spend_verification_time()
        log.warning("password_change_failed", user_id=user.id, outcome=LoginResult.PAUSED.value)
        return LoginResult.PAUSED
    if not user.check_password(current):
        user.failed_logins += 1
        user.last_failed_login_at = utcnow()
        db.session.commit()
        log.warning("password_change_failed", user_id=user.id, outcome=LoginResult.WRONG_PASSWORD.value)
        return LoginResult.WRONG_PASSWORD
    user.set_password(new)
    user.end_all_sessions()
    user.failed_logins = 0
    user.last_failed_login_at = None
    user.password_reset_requested_at = None
    db.session.commit()
    log.info("password_changed", user_id=user.id)
    return LoginResult.OK
