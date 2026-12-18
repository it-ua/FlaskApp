"""User account: login name and email, role, password, state, sessions, soft deletion."""

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import CheckConstraint, Enum, Index, String, event
from sqlalchemy.orm import (
    Mapped,
    ORMExecuteState,
    Session,
    mapped_column,
    relationship,
    validates,
    with_loader_criteria,
)

from app.extensions import db, login_manager
from app.models.base import Model, UTCDateTime

if TYPE_CHECKING:
    from app.models.token import Token

NAME_PATTERN = re.compile(r"[a-z0-9._-]{3,32}")
EMAIL_MAX_LENGTH = 254


def is_valid_name(value: str) -> bool:
    """Login name rule (lowercase already): 3-32 characters a-z 0-9 . _ -, so never an email."""
    return NAME_PATTERN.fullmatch(value) is not None


def is_valid_email(value: str) -> bool:
    """Email rule (lowercase already): something@something, at most EMAIL_MAX_LENGTH characters."""
    local, at, domain = value.partition("@")
    return bool(local and at and domain) and len(value) <= EMAIL_MAX_LENGTH


PASSWORD_MAX_LENGTH = 128

# argon2id with the library defaults (RFC 9106 low-memory profile)
password_hasher = PasswordHasher()


class Role(StrEnum):
    USER = "user"
    ADMIN = "admin"


class UserStatus(StrEnum):
    """The most important state of an account, for one badge in the user list."""

    BLOCKED = "blocked"
    NOT_ACTIVATED = "not_activated"
    RESET_REQUESTED = "reset_requested"
    ACTIVE = "active"


class User(Model):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("password_hash <> ''", name="password_hash_not_empty"),)

    # Login name; sign-in accepts it or the email. Both unique among present users (indexes below the class)
    name: Mapped[str] = mapped_column(String(32))
    email: Mapped[str] = mapped_column(String(EMAIL_MAX_LENGTH))
    role: Mapped[Role] = mapped_column(
        Enum(
            Role,
            name="role",
            # Plain VARCHAR without CHECK: a new role needs no migration; the application validates
            native_enum=False,
            create_constraint=False,
            validate_strings=True,
            length=16,
            values_callable=lambda roles: [role.value for role in roles],
        ),
        default=Role.USER,
    )
    # NULL until the user sets a password from the invitation link
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_blocked: Mapped[bool] = mapped_column(default=False)
    # Part of the session id: increasing it ends every session of the user
    session_version: Mapped[int] = mapped_column(default=1)
    failed_logins: Mapped[int] = mapped_column(default=0)
    last_failed_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    password_reset_requested_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Soft deletion: set when an administrator deletes the user, who then disappears from every query
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # passive_deletes: the database removes the tokens (ON DELETE CASCADE)
    tokens: Mapped[list[Token]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @validates("name")
    def _normalize_name(self, key: str, value: str) -> str:
        value = value.strip().lower()
        if not is_valid_name(value):
            raise ValueError("name: 3-32 characters, a-z 0-9 . _ -")
        return value

    @validates("email")
    def _normalize_email(self, key: str, value: str) -> str:
        value = value.strip().lower()
        if not is_valid_email(value):
            raise ValueError("invalid email")
        return value

    @property
    def is_activated(self) -> bool:
        return self.password_hash is not None

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def status(self) -> UserStatus:
        if self.is_blocked:
            return UserStatus.BLOCKED
        if not self.is_activated:
            return UserStatus.NOT_ACTIVATED
        if self.password_reset_requested_at is not None:
            return UserStatus.RESET_REQUESTED
        return UserStatus.ACTIVE

    # Flask-Login interface (instead of UserMixin, whose is_active is always True)
    is_authenticated = True
    is_anonymous = False

    @property
    def is_active(self) -> bool:  # inactive users cannot log in
        return self.is_activated and not self.is_blocked and self.deleted_at is None

    def get_id(self) -> str:
        return f"{self.id}:{self.session_version}"

    def end_all_sessions(self) -> None:
        self.session_version += 1

    def set_password(self, password: str) -> None:
        """Hash and store; the minimal length is checked by the caller (it is configurable)."""
        if not password or len(password) > PASSWORD_MAX_LENGTH:
            raise ValueError(f"password must be 1-{PASSWORD_MAX_LENGTH} characters")
        self.password_hash = password_hasher.hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash or not password or len(password) > PASSWORD_MAX_LENGTH:
            return False
        try:
            password_hasher.verify(self.password_hash, password)
        except VerificationError, InvalidHashError:
            return False
        if password_hasher.check_needs_rehash(self.password_hash):
            self.password_hash = password_hasher.hash(password)
        return True


# A deleted user frees the login and the email: unique only where deleted_at IS NULL (partial index)
for _column in (User.name, User.email):
    Index(
        f"ix_users_{_column.key}",
        _column,
        unique=True,
        postgresql_where=User.deleted_at.is_(None),
        sqlite_where=User.deleted_at.is_(None),
    )


@contextmanager
def include_deleted() -> Iterator[None]:
    """Show deleted users to every query of the block, also to those a library builds (e.g. the count of
    db.paginate, which wraps the statement in a subquery and so loses its execution options).
    """
    before = db.session.info.get("include_deleted", False)
    db.session.info["include_deleted"] = True
    try:
        yield
    finally:
        db.session.info["include_deleted"] = before


@event.listens_for(Session, "do_orm_execute")
def _hide_deleted_users(state: ORMExecuteState) -> None:
    """Leave deleted users out of every ORM SELECT; ask for them with execution_options(include_deleted=True)
    or, for a whole block, with include_deleted().

    The "soft delete" recipe of the SQLAlchemy documentation (with_loader_criteria in do_orm_execute).
    """
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and not state.execution_options.get("include_deleted", False)
        and not state.session.info.get("include_deleted", False)
    ):
        state.statement = state.statement.options(
            with_loader_criteria(User, User.deleted_at.is_(None), include_aliases=True)
        )


@login_manager.user_loader
def load_user(session_id: str) -> User | None:
    user_id, separator, version = session_id.partition(":")
    if not (separator and user_id.isdigit() and version.isdigit()):
        return None
    user = db.session.get(User, int(user_id))
    if user is None or user.session_version != int(version) or not user.is_active:
        return None
    return user
