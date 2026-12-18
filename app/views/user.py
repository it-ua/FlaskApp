"""User management for administrators: lists, user page, new user, editing, blocking, links, deleting."""

import structlog
from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import login_required
from pydantic import ValidationError
from werkzeug.wrappers import Response

from app.forms.user import UserForm
from app.models import Role, TokenPurpose, User
from app.models.token import LIFETIMES
from app.schemas.user import UserListQuery
from app.services.link import password_link
from app.services.user import (
    UserError,
    block_user,
    create_user,
    delete_user,
    deleted_user,
    get_user,
    issue_password_reset,
    list_users,
    reissue_invite,
    restore_user,
    unblock_user,
    update_user,
)
from app.views.auth import signed_in_user
from app.views.decorators import admin_required

log = structlog.get_logger()

WRONG_LINK = "Для цього користувача таке посилання видати не можна."

FIELD_ERRORS = {
    "name": "Цей логін уже зайнятий.",
    "email": "Цей email уже зайнятий.",
    "role": "Свою роль змінити не можна.",
}


def refusal(form: UserForm, failure: UserError) -> str | None:
    """Show a refusal of the service under its form field; the message for the whole form if there is none."""
    if failure.field in FIELD_ERRORS and failure.field in form:
        field = form[failure.field]
        field.errors = [*field.errors, FIELD_ERRORS[failure.field]]
        return None
    return "Логін або email уже зайнятий."  # taken by a concurrent request: the database does not say which


bp = Blueprint("user", __name__, url_prefix="/users")


@bp.get("")
@login_required
@admin_required
def index() -> str:
    return user_list(deleted=False)


@bp.get("/deleted")
@login_required
@admin_required
def deleted() -> str:
    return user_list(deleted=True)


def user_list(deleted: bool) -> str:
    try:
        query = UserListQuery.model_validate(request.args.to_dict())
    except ValidationError:
        abort(400)
    users = list_users(query, current_app.config["ITEMS_PER_PAGE"], deleted=deleted)
    return render_template("user/index.html", users=users, query=query, deleted=deleted)


@bp.get("/<int:user_id>")
@login_required
@admin_required
def show(user_id: int) -> str:
    user = get_user(user_id) or abort(404)
    return render_template("user/show.html", user=user)


@bp.route("/new", methods=["GET", "POST"])
@login_required
@admin_required
def create() -> Response | str:
    form = UserForm()
    error = None
    if form.validate_on_submit():
        try:
            user, raw = create_user(
                form.name.data or "", form.email.data or "", Role(form.role.data), admin=signed_in_user()
            )
        except UserError as failure:
            error = refusal(form, failure)
        else:
            return link_page(user, raw, TokenPurpose.INVITE, f"Користувача {user.name} створено")
    elif form.is_submitted():
        log.info("form_invalid", form="user_create", fields=sorted(form.errors))
    return render_template("user/form.html", form=form, user=None, error=error)


@bp.route("/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@admin_required
def edit(user_id: int) -> Response | str:
    user = get_user(user_id) or abort(404)
    admin = signed_in_user()
    form = UserForm(obj=user)
    own = user.id == admin.id
    if own:
        del form.role  # an administrator cannot change their own role
    error = None
    if form.validate_on_submit():
        role = user.role if own else Role(form.role.data)
        try:
            update_user(user, form.name.data or "", form.email.data or "", role, admin=admin)
        except UserError as failure:
            error = refusal(form, failure)
        else:
            flash("Зміни збережено.", "success")
            return redirect(url_for("user.show", user_id=user.id), 303)
    elif form.is_submitted():
        log.info("form_invalid", form="user_edit", fields=sorted(form.errors))
    return render_template("user/form.html", form=form, user=user, error=error)


def link_page(user: User, raw: str, purpose: TokenPurpose, message: str) -> Response:
    """The only time the link is shown: right in the response to the POST, never stored, never cached."""
    minutes = int(LIFETIMES[purpose].total_seconds() // 60)
    lifetime = f"{minutes // 60} год" if minutes % 60 == 0 else f"{minutes} хв"
    response = make_response(
        render_template(
            "user/link.html",
            user=user,
            link=password_link(raw, purpose),
            purpose=purpose.value,
            message=message,
            lifetime=lifetime,
        )
    )
    response.headers["Cache-Control"] = "no-store"
    return response


# --- actions on the user page: POST only (CSRF), back to the page with a message ---


def back_to(user: User, message: str, category: str = "success") -> Response:
    flash(message, category)
    return redirect(url_for("user.show", user_id=user.id), 303)


@bp.post("/<int:user_id>/block")
@login_required
@admin_required
def block(user_id: int) -> Response:
    user = get_user(user_id) or abort(404)
    try:
        block_user(user, signed_in_user())
    except UserError:
        return back_to(user, "Себе заблокувати не можна.", "error")
    return back_to(user, "Користувача заблоковано, його сесії завершено.")


@bp.post("/<int:user_id>/unblock")
@login_required
@admin_required
def unblock(user_id: int) -> Response:
    user = get_user(user_id) or abort(404)
    unblock_user(user, signed_in_user())
    return back_to(user, "Користувача розблоковано.")


@bp.post("/<int:user_id>/invite")
@login_required
@admin_required
def invite(user_id: int) -> Response:
    user = get_user(user_id) or abort(404)
    try:
        raw = reissue_invite(user, admin=signed_in_user())
    except UserError:  # already has a password: needs a password link instead
        return back_to(user, WRONG_LINK, "error")
    return link_page(user, raw, TokenPurpose.INVITE, f"Нове запрошення для {user.name}")


@bp.post("/<int:user_id>/reset-link")
@login_required
@admin_required
def reset_link(user_id: int) -> Response:
    user = get_user(user_id) or abort(404)
    try:
        raw = issue_password_reset(user, admin=signed_in_user())
    except UserError:  # no password yet: needs an invitation instead
        return back_to(user, WRONG_LINK, "error")
    return link_page(user, raw, TokenPurpose.PASSWORD_RESET, f"Посилання для нового пароля {user.name}")


# --- deleting and restoring ---


@bp.route("/<int:user_id>/delete", methods=["GET", "POST"])
@login_required
@admin_required
def delete(user_id: int) -> Response | str:
    """GET asks for confirmation, POST deletes."""
    user = get_user(user_id) or abort(404)
    admin = signed_in_user()
    if user.id == admin.id:
        return back_to(user, "Себе видалити не можна.", "error")
    if request.method == "GET":
        return render_template("user/delete.html", user=user)
    delete_user(user, admin)
    flash(f"Користувача {user.name} видалено.", "success")
    return redirect(url_for("user.index"), 303)


@bp.post("/<int:user_id>/restore")
@login_required
@admin_required
def restore(user_id: int) -> Response:
    user = deleted_user(user_id) or abort(404)
    try:
        restore_user(user.id, signed_in_user())
    except UserError:
        flash(f"Не вдалося відновити {user.name}: логін або email уже зайнятий.", "error")
        return redirect(url_for("user.deleted"), 303)
    return back_to(user, "Користувача відновлено.")
