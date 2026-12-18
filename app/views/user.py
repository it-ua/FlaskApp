"""User management for administrators: list, user page."""

from flask import Blueprint, abort, current_app, render_template, request
from flask_login import login_required
from pydantic import ValidationError

from app.schemas.user import UserListQuery
from app.services.user import get_user, list_users
from app.views.decorators import admin_required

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
