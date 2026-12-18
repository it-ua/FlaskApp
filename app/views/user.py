"""User list for administrators."""

from flask import Blueprint, render_template
from flask_login import login_required

from app.views.decorators import admin_required

bp = Blueprint("user", __name__, url_prefix="/users")


@bp.get("")
@login_required
@admin_required
def index() -> str:
    return render_template("user/index.html")
