"""Sign-in: password check, growing pause after failures, equal timing. No request, flash or forms here."""

from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from functools import cache

from app.extensions import db
from app.models import User
from app.models.base import utcnow
from app.models.user import password_hasher
from app.services.user import find_by_login

FREE_FAILURES = 5
FIRST_PAUSE = timedelta(seconds=30)
MAX_PAUSE = timedelta(minutes=15)


class Outcome(StrEnum):
    """Why a sign-in ended as it did: for the log only, the page shows one message for every failure."""

    OK = "ok"
    UNKNOWN = "unknown"
    NOT_ACTIVATED = "not_activated"
    BLOCKED = "blocked"
    PAUSED = "paused"
    WRONG_PASSWORD = "wrong_password"


@dataclass(frozen=True)
class Attempt:
    login: str
    outcome: Outcome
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


def authenticate(login: str, password: str) -> Attempt:
    login = login.strip().lower()
    user = find_by_login(login)
    if user is None:
        _spend_verification_time()
        return Attempt(login, Outcome.UNKNOWN)
    if not user.is_activated:
        _spend_verification_time()
        return Attempt(login, Outcome.NOT_ACTIVATED)
    if user.is_blocked:
        _spend_verification_time()
        return Attempt(login, Outcome.BLOCKED)
    if _is_paused(user):
        _spend_verification_time()
        return Attempt(login, Outcome.PAUSED)
    if not user.check_password(password):
        user.failed_logins += 1
        user.last_failed_login_at = utcnow()
        db.session.commit()
        return Attempt(login, Outcome.WRONG_PASSWORD)
    user.failed_logins = 0
    user.last_failed_login_at = None
    user.last_login_at = utcnow()
    db.session.commit()
    return Attempt(login, Outcome.OK, user)
