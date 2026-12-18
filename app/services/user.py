"""Users: creation with an invitation, lookup by login, the list. No request, flash or forms here."""

import structlog
from flask_sqlalchemy.pagination import Pagination
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Role, Token, TokenPurpose, User
from app.schemas.user import UserListQuery

log = structlog.get_logger("app.users")


class UserError(Exception):
    """An operation that cannot be done; the message is safe to show to an administrator."""


def find_by_login(login: str) -> User | None:
    """Sign-in accepts the name or the email (a name cannot contain @)."""
    login = login.strip().lower()
    if not login:
        return None
    return db.session.scalar(select(User).where(or_(User.name == login, User.email == login)))


def create_user(name: str, email: str, role: Role = Role.USER) -> tuple[User, str]:
    """New user without a password, plus the raw invitation token, in one transaction."""
    try:
        user = User(name=name, email=email, role=role)
    except ValueError as error:
        raise UserError(str(error)) from error
    if db.session.scalar(select(User.id).where(or_(User.name == user.name, User.email == user.email))):
        raise UserError("name or email is already taken")
    db.session.add(user)
    raw = Token.issue(user, TokenPurpose.INVITE)
    try:
        db.session.commit()
    except IntegrityError as error:  # taken by a concurrent request after the check above
        db.session.rollback()
        raise UserError("name or email is already taken") from error
    log.info("user_created", user_id=user.id, role=user.role.value)
    return user, raw


def reissue_invite(user: User) -> str:
    """A new invitation (the previous one stops working), for a user who has not set a password yet."""
    if user.is_activated:
        raise UserError("user is already activated")
    raw = Token.issue(user, TokenPurpose.INVITE)
    db.session.commit()
    log.info("invitation_issued", user_id=user.id)
    return raw


def issue_password_reset(user: User) -> str:
    """A password reset link token (the previous one stops working). The password stays until the link is used."""
    if not user.is_activated:
        raise UserError("user has no password yet: use `flask users invite`")
    raw = Token.issue(user, TokenPurpose.PASSWORD_RESET)
    db.session.commit()
    log.info("password_reset_issued", user_id=user.id)
    return raw


def list_users(query: UserListQuery, per_page: int) -> Pagination:
    """One page of users sorted by login; `query.q` is part of the login or email (% and _ match themselves).

    A page past the end aborts with 404 (db.paginate's error_out); the first page always exists.
    """
    statement = select(User).order_by(User.name)
    if query.q:
        search = query.q.lower()  # names and emails are stored in lower case
        statement = statement.where(
            or_(User.name.contains(search, autoescape=True), User.email.contains(search, autoescape=True))
        )
    return db.paginate(statement, page=query.page, per_page=per_page)
