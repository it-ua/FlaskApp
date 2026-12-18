"""Users: creation with an invitation, lookup by login, the list, dashboard figures. No request, flash or forms here."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from flask_sqlalchemy.pagination import Pagination
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Role, Token, TokenPurpose, User
from app.models.base import utcnow
from app.models.user import include_deleted
from app.schemas.user import UserListQuery

log = structlog.get_logger("app.users")


class UserError(Exception):
    """An operation that cannot be done; the message is safe to show to an administrator.

    field: the form field at fault, when there is one (e.g. "name" for a login that is already taken).
    """

    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(message)
        self.field = field


def _ensure_free(name: str, email: str, user_id: int | None = None) -> None:
    """Login and email belong to no other present user. The unique indexes enforce it; this names the field."""
    for field, column, value in (("name", User.name, name), ("email", User.email, email)):
        if db.session.scalar(select(User.id).where(column == value, User.id != user_id)):
            raise UserError(f"{field} is already taken", field=field)


def get_user(user_id: int) -> User | None:
    """A present (not deleted) user by id.

    A query, not session.get(): that returns an object from the session without SQL, so the filter of deleted
    users would not apply to one deleted in the same session.
    """
    return db.session.scalar(select(User).where(User.id == user_id))


def find_by_login(login: str) -> User | None:
    """Sign-in accepts the name or the email (a name cannot contain @)."""
    login = login.strip().lower()
    if not login:
        return None
    return db.session.scalar(select(User).where(or_(User.name == login, User.email == login)))


def create_user(name: str, email: str, role: Role = Role.USER, admin: User | None = None) -> tuple[User, str]:
    """New user without a password, plus the raw invitation token, in one transaction.

    admin: who creates the user, for the log; none for the first administrator created from the command line.
    """
    try:
        user = User(name=name, email=email, role=role)
    except ValueError as error:
        raise UserError(str(error)) from error
    _ensure_free(user.name, user.email)
    db.session.add(user)
    raw = Token.issue(user, TokenPurpose.INVITE)
    try:
        db.session.commit()
    except IntegrityError as error:  # taken by a concurrent request after the check above
        db.session.rollback()
        raise UserError("name or email is already taken") from error
    log.info("user_created", admin_id=admin.id if admin else None, user_id=user.id, role=user.role.value)
    return user, raw


def reissue_invite(user: User, admin: User | None = None) -> str:
    """A new invitation (the previous one stops working), for a user who has not set a password yet.

    admin: who issues it, for the log; none from the command line.
    """
    if user.is_activated:
        raise UserError("user is already activated")
    raw = Token.issue(user, TokenPurpose.INVITE)
    db.session.commit()
    log.info("invitation_issued", admin_id=admin.id if admin else None, user_id=user.id)
    return raw


def issue_password_reset(user: User, admin: User | None = None) -> str:
    """A password reset link token (the previous one stops working). The password stays until the link is used.

    admin: who issues it, for the log; none from the command line.
    """
    if not user.is_activated:
        raise UserError("user has no password yet: use `flask users invite`")
    raw = Token.issue(user, TokenPurpose.PASSWORD_RESET)
    db.session.commit()
    log.info("password_reset_issued", admin_id=admin.id if admin else None, user_id=user.id)
    return raw


def list_users(query: UserListQuery, per_page: int, deleted: bool = False) -> Pagination:
    """One page of users sorted by login; `query.q` is part of the login or email (% and _ match themselves).

    deleted: list only the deleted users instead of the present ones.

    A page past the end aborts with 404 (db.paginate's error_out); the first page always exists.
    """
    statement = select(User).order_by(User.name)
    if deleted:
        statement = statement.where(User.deleted_at.is_not(None))
    if query.q:
        search = query.q.lower()  # names and emails are stored in lower case
        statement = statement.where(
            or_(User.name.contains(search, autoescape=True), User.email.contains(search, autoescape=True))
        )
    if not deleted:
        return db.paginate(statement, page=query.page, per_page=per_page)
    with include_deleted():  # both queries of db.paginate: the page and the count
        return db.paginate(statement, page=query.page, per_page=per_page)


# --- dashboard ---


@dataclass(frozen=True)
class UserCounts:
    """Every account is in exactly one of active, not_activated, blocked."""

    total: int
    active: int  # can sign in, also with a pending "forgot password" request
    signed_in_30_days: int  # active ones that signed in during the last 30 days
    not_activated: int  # invited, no password yet
    blocked: int
    reset_requested: int  # active ones waiting for a password link


def user_counts(now: datetime | None = None) -> UserCounts:
    """All figures in one query (COUNT ... FILTER, on SQLite and PostgreSQL)."""
    since = (now or datetime.now(UTC)) - timedelta(days=30)
    activated = User.password_hash.is_not(None)
    unblocked = User.is_blocked.is_(False)
    row = db.session.execute(
        select(
            func.count(),
            func.count().filter(unblocked, activated),
            func.count().filter(unblocked, activated, User.last_login_at >= since),
            func.count().filter(unblocked, User.password_hash.is_(None)),
            func.count().filter(User.is_blocked.is_(True)),
            func.count().filter(unblocked, activated, User.password_reset_requested_at.is_not(None)),
        ).select_from(User)
    ).one()
    return UserCounts(*row)


def reset_requests(limit: int) -> Sequence[User]:
    """Users waiting for a password link, newest request first; blocked ones are not waiting."""
    return db.session.scalars(
        select(User)
        .where(User.password_reset_requested_at.is_not(None), User.is_blocked.is_(False))
        .order_by(User.password_reset_requested_at.desc())
        .limit(limit)
    ).all()


def pending_invitations(limit: int) -> Sequence[User]:
    """Invited users without a password, newest first."""
    return db.session.scalars(
        select(User)
        .where(User.password_hash.is_(None), User.is_blocked.is_(False))
        .order_by(User.created_at.desc())
        .limit(limit)
    ).all()


def recent_sign_ins(limit: int) -> Sequence[User]:
    return db.session.scalars(
        select(User).where(User.last_login_at.is_not(None)).order_by(User.last_login_at.desc()).limit(limit)
    ).all()


EDITABLE_FIELDS = ("name", "email", "role")


def update_user(user: User, name: str, email: str, role: Role, admin: User) -> list[str]:
    """Change the login, email and role; returns the names of the changed fields.

    An administrator cannot change their own role. On a refusal nothing changes (the session is rolled back).
    """
    if user.id == admin.id and role != user.role:
        raise UserError("you cannot change your own role", field="role")
    before = {field: getattr(user, field) for field in EDITABLE_FIELDS}
    try:
        # no_autoflush: the check below must not send the new values to the database before it runs
        with db.session.no_autoflush:
            user.name = name
            user.email = email
            user.role = role
            _ensure_free(user.name, user.email, user.id)
    except ValueError as error:
        db.session.rollback()
        raise UserError(str(error)) from error
    except UserError:
        db.session.rollback()
        raise
    changed = [field for field, value in before.items() if getattr(user, field) != value]
    if not changed:
        return []
    try:
        db.session.commit()
    except IntegrityError as error:  # taken by a concurrent request after the check above
        db.session.rollback()
        raise UserError("name or email is already taken") from error
    log.info("user_updated", admin_id=admin.id, user_id=user.id, fields=changed)
    return changed


# --- blocking ---


def block_user(user: User, admin: User) -> None:
    """The user cannot sign in, and every session ends. Links stay: they only set a password."""
    if user.id == admin.id:
        raise UserError("you cannot block yourself")
    user.is_blocked = True
    user.end_all_sessions()
    db.session.commit()
    log.info("user_blocked", admin_id=admin.id, user_id=user.id)


def unblock_user(user: User, admin: User) -> None:
    user.is_blocked = False
    db.session.commit()
    log.info("user_unblocked", admin_id=admin.id, user_id=user.id)


# --- deletion ---


def deleted_user(user_id: int) -> User | None:
    """A deleted user by id: every other query leaves them out."""
    return db.session.scalar(
        select(User).where(User.id == user_id, User.deleted_at.is_not(None)).execution_options(include_deleted=True)
    )


def delete_user(user: User, admin: User) -> None:
    """Soft delete: the user disappears, sessions and links stop working, login and email become free."""
    if user.id == admin.id:
        raise UserError("you cannot delete yourself")
    user.deleted_at = utcnow()
    user.end_all_sessions()
    db.session.execute(delete(Token).where(Token.user_id == user.id))
    db.session.commit()
    log.info("user_deleted", admin_id=admin.id, user_id=user.id)


def restore_user(user_id: int, admin: User) -> User:
    """Bring a deleted user back, unless somebody else took the login or the email meanwhile."""
    user = deleted_user(user_id)
    if user is None:
        raise UserError("no such deleted user")
    _ensure_free(user.name, user.email, user.id)
    user.deleted_at = None
    try:
        db.session.commit()
    except IntegrityError as error:  # taken by a concurrent request after the check above
        db.session.rollback()
        raise UserError("name or email is already taken") from error
    log.info("user_restored", admin_id=admin.id, user_id=user.id)
    return user
