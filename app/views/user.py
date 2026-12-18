"""User list for administrators."""

from flask import Blueprint, abort, current_app, render_template, request
from flask_login import login_required
from pydantic import ValidationError

from app.schemas.user import UserListQuery
from app.services.user import list_users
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
