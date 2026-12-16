"""One-time tokens for invitations and password resets. Only their SHA-256 hash is stored."""

import hashlib
import secrets
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Self

from sqlalchemy import ColumnElement, Enum, ForeignKey, String, delete, select, update
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import Model, UTCDateTime, utcnow
from app.models.user import User


class TokenPurpose(StrEnum):
    INVITE = "invite"
    PASSWORD_RESET = "password_reset"


LIFETIMES = {
    TokenPurpose.INVITE: timedelta(hours=24),
    TokenPurpose.PASSWORD_RESET: timedelta(minutes=30),
}


def hash_token(raw: str) -> str:
    # A fast hash is enough: the token is 32 random bytes, not a password
    return hashlib.sha256(raw.encode()).hexdigest()


class Token(Model):
    __tablename__ = "tokens"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[TokenPurpose] = mapped_column(
        Enum(
            TokenPurpose,
            name="token_purpose",
            # Same as User.role: plain VARCHAR, validated by the application
            native_enum=False,
            create_constraint=False,
            validate_strings=True,
            length=32,
            values_callable=lambda purposes: [purpose.value for purpose in purposes],
        )
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    user: Mapped[User] = relationship(back_populates="tokens")

    @classmethod
    def issue(cls, user: User, purpose: TokenPurpose) -> str:
        """Create a token, replacing unused ones of the same purpose. Returns the only copy of the raw token."""
        if user.id is None:  # a new user: needs its id for the query below
            db.session.add(user)
            db.session.flush()
        db.session.execute(delete(cls).where(cls.user_id == user.id, cls.purpose == purpose, cls.used_at.is_(None)))
        raw = secrets.token_urlsafe(32)
        db.session.add(
            cls(user=user, purpose=purpose, token_hash=hash_token(raw), expires_at=utcnow() + LIFETIMES[purpose])
        )
        return raw

    @classmethod
    def _valid(cls, raw: str, purpose: TokenPurpose) -> tuple[ColumnElement[Any], ...]:
        return (
            cls.token_hash == hash_token(raw),
            cls.purpose == purpose,
            cls.used_at.is_(None),
            cls.expires_at > utcnow(),
        )

    @classmethod
    def find(cls, raw: str, purpose: TokenPurpose) -> Self | None:
        """The valid token, without using it (e.g. to show the form behind the link)."""
        if not raw:
            return None
        return db.session.scalar(select(cls).where(*cls._valid(raw, purpose)))

    @classmethod
    def consume(cls, raw: str, purpose: TokenPurpose) -> User | None:
        """Mark the token used and return its user. One UPDATE: two concurrent requests cannot both succeed."""
        if not raw:
            return None
        user_id = db.session.scalar(
            update(cls).where(*cls._valid(raw, purpose)).values(used_at=utcnow()).returning(cls.user_id)
        )
        return db.session.get(User, user_id) if user_id is not None else None
