"""User management for administrators: list, user page, new user."""

import structlog
from flask import Blueprint, Response, abort, current_app, make_response, render_template, request
from flask_login import login_required
from pydantic import ValidationError

from app.forms.user import UserForm
from app.models import Role, TokenPurpose, User
from app.models.token import LIFETIMES
from app.schemas.user import UserListQuery
from app.services.link import password_link
from app.services.user import UserError, create_user, get_user, list_users
from app.views.auth import signed_in_user
from app.views.decorators import admin_required

log = structlog.get_logger()

TAKEN = {"name": "Цей логін уже зайнятий.", "email": "Цей email уже зайнятий."}

bp = Blueprint("user", __name__, url_prefix="/users")


@bp.get("")
@login_required
@admin_required
def index() -> str:
    try:
        query = UserListQuery.model_validate(request.args.to_dict())
    except ValidationError:
        abort(400)
    users = list_users(query, current_app.config["ITEMS_PER_PAGE"])
    return render_template("user/index.html", users=users, query=query)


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
        except UserError as taken:
            if taken.field in TAKEN:
                getattr(form, taken.field).errors.append(TAKEN[taken.field])
            else:  # taken by a concurrent request: the database does not say which one
                error = "Логін або email уже зайнятий."
        else:
            return link_page(user, raw, TokenPurpose.INVITE, f"Користувача {user.name} створено")
    elif form.is_submitted():
        log.info("form_invalid", form="user_create", fields=sorted(form.errors))
    return render_template("user/create.html", form=form, error=error)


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
