"""Sign-in and sign-out, and the rule that every page needs sign-in unless marked @public."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import structlog
from flask import Blueprint, Flask, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_user, logout_user
from werkzeug.wrappers import Response

from app.extensions import login_manager
from app.forms.auth import ChangePasswordForm, ForgotPasswordForm, LoginForm, SetPasswordForm
from app.models import TokenPurpose, User
from app.models.base import utcnow
from app.services.auth import (
    LoginResult,
    authenticate,
    change_password,
    link_user,
    request_password_reset,
    set_password_from_link,
)

bp = Blueprint("auth", __name__)
log = structlog.get_logger("app.auth")

FAILURE_MESSAGE = "Не вдалося увійти. Перевірте логін і пароль або спробуйте пізніше."
SIGNED_IN_AT = "signed_in_at"


def public[F: Callable[..., Any]](view: F) -> F:
    """Open the view to visitors who are not signed in. Everything else is closed."""
    view.is_public = True  # pyright: ignore[reportFunctionMemberAccess]
    return view


def is_public(endpoint: str) -> bool:
    if endpoint == "static":
        return True
    return getattr(current_app.view_functions[endpoint], "is_public", False)


def signed_in_user() -> User:
    """The real User behind current_user, for code that needs the type (pages are closed by default)."""
    user = current_user._get_current_object()  # pyright: ignore[reportAttributeAccessIssue]
    if not isinstance(user, User):
        raise TypeError("no signed-in user on a page that requires sign-in")
    return user


def safe_next(target: str | None) -> str:
    """Only a path on this site: no scheme, no host, no //host, no backslash or line breaks."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return "/"
    if any(char in target for char in "\\\r\n"):
        return "/"
    parts = urlsplit(target)
    if parts.scheme or parts.netloc:
        return "/"
    return target


def session_expired(lifetime: timedelta) -> bool:
    try:
        signed_in_at = datetime.fromisoformat(session[SIGNED_IN_AT])
    except KeyError, TypeError, ValueError:
        return True
    return utcnow() - signed_in_at > lifetime


def init_app(app: Flask) -> None:
    # Flask-Login has no type hints; pyright infers None from its __init__
    login_manager.login_view = "auth.login"  # pyright: ignore[reportAttributeAccessIssue]
    login_manager.login_message = "Увійдіть, щоб відкрити цю сторінку."
    login_manager.login_message_category = "info"

    @app.before_request
    def require_sign_in() -> Response | None:
        if request.endpoint is None or request.endpoint == "static":  # 404, 405, files: no user, no database
            return None
        if current_user.is_authenticated and session_expired(app.config["SESSION_LIFETIME"]):
            log.info("session_expired", user_id=current_user.id)
            logout_user()
            session.clear()
        if is_public(request.endpoint) or current_user.is_authenticated:
            return None
        return login_manager.unauthorized()


@bp.route("/login", methods=["GET", "POST"])
@public
def login() -> Response | str:
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = LoginForm()
    error = None
    if form.validate_on_submit():
        attempt = authenticate(form.login.data or "", form.password.data or "")
        if attempt.user is not None:
            session.clear()  # nothing from before sign-in carries over
            # No "remember me". The browser may keep the cookie (tab restore), so the limit is SESSION_LIFETIME
            login_user(attempt.user)
            session[SIGNED_IN_AT] = utcnow().isoformat()
            return redirect(safe_next(request.args.get("next")))
        error = FAILURE_MESSAGE
    elif form.is_submitted():
        # Field names only: messages of a custom validator could quote the typed value
        log.info("form_invalid", form="login", fields=sorted(form.errors))
    return render_template("auth/login.html", form=form, error=error)


@bp.post("/logout")
def logout() -> Response:
    log.info("sign_out", user_id=current_user.id)
    logout_user()
    session.clear()
    flash("Ви вийшли.", "info")
    return redirect(url_for("auth.login"))


FORGOT_ANSWER = "Запит прийнято. Зверніться до адміністратора, щоб отримати посилання для нового пароля."


@bp.route("/forgot", methods=["GET", "POST"])
@public
def forgot_password() -> Response | str:
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = ForgotPasswordForm()
    if form.validate_on_submit():
        request_password_reset(form.login.data or "")
        # The same answer for every login: it must not tell whether the user exists
        flash(FORGOT_ANSWER, "info")
        return redirect(url_for("auth.login"))
    if form.is_submitted():
        log.info("form_invalid", form="forgot_password", fields=sorted(form.errors))
    return render_template("auth/forgot_password.html", form=form)


def password_page(raw: str, purpose: TokenPurpose) -> Response | tuple[str, int] | str:
    """Shared by the invitation and the reset link: the purpose comes from the URL, a token works only for its own."""
    user = link_user(raw, purpose)
    if user is None:
        return render_template("auth/link_invalid.html"), 404
    form = SetPasswordForm()
    if form.validate_on_submit():
        if set_password_from_link(raw, purpose, form.password.data or "") is None:  # used meanwhile
            return render_template("auth/link_invalid.html"), 404
        flash("Пароль встановлено. Увійдіть з новим паролем.", "success")
        return redirect(url_for("auth.login"))
    if form.is_submitted():
        log.info("form_invalid", form="set_password", fields=sorted(form.errors))
    return render_template("auth/set_password.html", form=form, user=user, purpose=purpose)


@bp.route("/invite/<token>", methods=["GET", "POST"])
@public
def accept_invite(token: str) -> Response | tuple[str, int] | str:
    return password_page(token, TokenPurpose.INVITE)


@bp.route("/reset/<token>", methods=["GET", "POST"])
@public
def reset_password(token: str) -> Response | tuple[str, int] | str:
    return password_page(token, TokenPurpose.PASSWORD_RESET)


@bp.route("/account/password", methods=["GET", "POST"])
def change_own_password() -> Response | str:
    form = ChangePasswordForm()
    error = None
    if form.validate_on_submit():
        user = signed_in_user()
        result = change_password(user, form.current.data or "", form.password.data or "")
        if result is LoginResult.OK:
            # Every session ended with the new session version; sign this one in again, same lifetime
            signed_in_at = session.get(SIGNED_IN_AT)
            login_user(user)
            session[SIGNED_IN_AT] = signed_in_at
            flash("Пароль змінено. Інші сесії завершено.", "success")
            return redirect(url_for("main.index"))
        if result is LoginResult.PAUSED:
            error = "Забагато невдалих спроб, спробуйте пізніше."
        else:
            form.current.errors = ["Неправильний поточний пароль."]
    elif form.is_submitted():
        log.info("form_invalid", form="change_password", fields=sorted(form.errors))
    return render_template("auth/change_password.html", form=form, error=error)
