"""Token model: random single-use tokens, only the hash is stored, separate purposes."""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Token, TokenPurpose, User

pytestmark = pytest.mark.usefixtures("database")

INVITE = TokenPurpose.INVITE
RESET = TokenPurpose.PASSWORD_RESET


@pytest.fixture
def user() -> User:
    user = User(name="ann", email="ann@example.com")
    db.session.add(user)
    db.session.commit()
    return user


def issue(user: User, purpose: TokenPurpose = INVITE) -> str:
    raw = Token.issue(user, purpose)
    db.session.commit()
    return raw


def stored_tokens() -> list[Token]:
    return list(db.session.scalars(select(Token)))


# --- issuing ---


def test_only_the_hash_is_stored(user: User):
    raw = issue(user)
    [token] = stored_tokens()
    assert token.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert raw not in token.token_hash


def test_tokens_are_long_and_random(user: User):
    first, second = issue(user), issue(user, RESET)
    assert len(first) >= 43  # 32 random bytes, URL-safe
    assert first != second


@pytest.mark.parametrize(("purpose", "lifetime"), [(INVITE, timedelta(hours=24)), (RESET, timedelta(minutes=30))])
def test_lifetime_depends_on_purpose(user: User, purpose: TokenPurpose, lifetime: timedelta):
    before = datetime.now(UTC)
    issue(user, purpose)
    [token] = stored_tokens()
    assert before + lifetime <= token.expires_at <= datetime.now(UTC) + lifetime


def test_new_token_replaces_previous_one_of_the_same_purpose(user: User):
    old = issue(user)
    reset = issue(user, RESET)
    new = issue(user)
    assert Token.find(old, INVITE) is None
    assert Token.find(new, INVITE) is not None
    assert Token.find(reset, RESET) is not None


# --- finding ---


def test_find_returns_the_valid_token(user: User):
    raw = issue(user)
    token = Token.find(raw, INVITE)
    assert token is not None
    assert token.user is user


def test_token_does_not_work_for_another_purpose(user: User):
    assert Token.find(issue(user, RESET), INVITE) is None


@pytest.mark.parametrize("raw", ["", "unknown", "x" * 500])
def test_unknown_token_finds_nothing(user: User, raw: str):
    issue(user)
    assert Token.find(raw, INVITE) is None


def test_expired_token_finds_nothing(user: User):
    raw = issue(user)
    [token] = stored_tokens()
    token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.session.commit()
    assert Token.find(raw, INVITE) is None
    assert Token.consume(raw, INVITE) is None


# --- single use ---


def test_token_can_be_consumed_once(user: User):
    raw = issue(user)
    assert Token.consume(raw, INVITE) is user
    db.session.commit()
    assert Token.consume(raw, INVITE) is None
    assert Token.find(raw, INVITE) is None
    [token] = stored_tokens()
    assert token.used_at is not None


def test_consume_checks_the_purpose(user: User):
    raw = issue(user, RESET)
    assert Token.consume(raw, INVITE) is None
    assert Token.consume(raw, RESET) is user


# --- lifecycle and integrity ---


def test_tokens_are_deleted_with_their_user(user: User):
    issue(user)
    issue(user, RESET)
    db.session.delete(user)
    db.session.commit()
    assert stored_tokens() == []


def test_token_must_belong_to_an_existing_user():
    db.session.add(
        Token(
            user_id=999,
            purpose=INVITE,
            token_hash="0" * 64,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
    )
    with pytest.raises(IntegrityError):
        db.session.commit()


def test_token_hashes_are_unique(user: User):
    expires = datetime.now(UTC) + timedelta(hours=1)
    db.session.add_all(
        [
            Token(user=user, purpose=INVITE, token_hash="0" * 64, expires_at=expires),
            Token(user=user, purpose=RESET, token_hash="0" * 64, expires_at=expires),
        ]
    )
    with pytest.raises(IntegrityError):
        db.session.commit()


def test_issue_for_a_user_not_yet_saved():
    new_user = User(name="bob", email="bob@example.com")
    raw = Token.issue(new_user, INVITE)
    db.session.commit()
    token = Token.find(raw, INVITE)
    assert token is not None
    assert token.user is new_user
