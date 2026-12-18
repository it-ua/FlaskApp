"""Sign-in, sign-out and passwords."""

from urllib.parse import urlsplit

import structlog
from flask import Blueprint, Flask, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_url, login_user, logout_user
from flask_wtf.csrf import CSRFError
from werkzeug.wrappers import Response

from app.extensions import login_manager
from app.forms.auth import ChangePasswordForm, ForgotPasswordForm, LoginForm, SetPasswordForm
from app.models import TokenPurpose, User
from app.services.auth import (
    LoginResult,
    authenticate,
    change_password,
    link_user,
    request_password_reset,
    set_password_from_link,
)
from app.views.error import render_error

bp = Blueprint("auth", __name__)
log = structlog.get_logger("app.auth")

FAILURE_MESSAGE = "Не вдалося увійти. Перевірте логін і пароль або спробуйте пізніше."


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


def init_app(app: Flask) -> None:
    # Flask-Login has no type hints; pyright infers None from its __init__
    login_manager.login_view = "auth.login"  # pyright: ignore[reportAttributeAccessIssue]
    login_manager.login_message = "Увійдіть, щоб відкрити цю сторінку."
    login_manager.login_message_category = "info"
    login_manager.unauthorized_handler(unauthorized)
    app.register_error_handler(CSRFError, csrf_error)


def is_htmx() -> bool:
    return request.headers.get("HX-Request") == "true"


def unauthorized() -> Response:
    """Flask-Login's default (message, redirect to sign-in with next), except for htmx requests.

    fetch follows a redirect by itself, so htmx would swap the sign-in page into a part of the page. Instead it gets
    401 with HX-Redirect (handled by htmx 4 for any status) and loads the sign-in page as a whole; next is the page
    the user was on (HX-Current-URL), not the URL of the htmx request.
    """
    flash(login_manager.login_message, login_manager.login_message_category)
    if not is_htmx():
        return redirect(login_url(login_manager.login_view, next_url=request.url))
    next_url = request.headers.get("HX-Current-URL") or request.url
    response = Response(status=401)
    response.headers["HX-Redirect"] = login_url(login_manager.login_view, next_url=next_url)
    return response


def csrf_error(error: CSRFError) -> Response | tuple[str, int]:
    """An expired session cookie takes the CSRF token with it, so an htmx POST fails here before the sign-in check:
    without a signed-in user it is the same case as an ended session. Anything else is a bad request.
    """
    if is_htmx() and not current_user.is_authenticated:
        return unauthorized()
    return render_error(error)


@bp.route("/login", methods=["GET", "POST"])
def login() -> Response | str:
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = LoginForm()
    error = None
    if form.validate_on_submit():
        attempt = authenticate(form.login.data or "", form.password.data or "")
        if attempt.user is not None:
            session.clear()  # nothing from before sign-in carries over
            login_user(attempt.user)  # no "remember me" cookie
            session.permanent = True  # Flask ends it after PERMANENT_SESSION_LIFETIME without requests
            return redirect(safe_next(request.args.get("next")))
        error = FAILURE_MESSAGE
    elif form.is_submitted():
        # Field names only: messages of a custom validator could quote the typed value
        log.info("form_invalid", form="login", fields=sorted(form.errors))
    return render_template("auth/login.html", form=form, error=error)


@bp.post("/logout")
@login_required
def logout() -> Response:
    log.info("sign_out", user_id=current_user.id)
    logout_user()
    session.clear()
    flash("Ви вийшли.", "info")
    return redirect(url_for("auth.login"))


FORGOT_ANSWER = "Запит прийнято. Зверніться до адміністратора, щоб отримати посилання для нового пароля."


@bp.route("/forgot", methods=["GET", "POST"])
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
def accept_invite(token: str) -> Response | tuple[str, int] | str:
    return password_page(token, TokenPurpose.INVITE)


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset_password(token: str) -> Response | tuple[str, int] | str:
    return password_page(token, TokenPurpose.PASSWORD_RESET)


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_own_password() -> Response | str:
    form = ChangePasswordForm()
    error = None
    if form.validate_on_submit():
        user = signed_in_user()
        result = change_password(user, form.current.data or "", form.password.data or "")
        if result is LoginResult.OK:
            login_user(user)  # every session ended with the new session version; sign this one in again
            flash("Пароль змінено. Інші сесії завершено.", "success")
            return redirect(url_for("main.index"))
        if result is LoginResult.PAUSED:
            error = "Забагато невдалих спроб, спробуйте пізніше."
        else:
            form.current.errors = ["Неправильний поточний пароль."]
    elif form.is_submitted():
        log.info("form_invalid", form="change_password", fields=sorted(form.errors))
    return render_template("auth/change_password.html", form=form, error=error)
