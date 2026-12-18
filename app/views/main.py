from flask import Blueprint, redirect, render_template, request, session
from flask_login import login_required
from werkzeug.wrappers import Response

from app.views.auth import safe_next

bp = Blueprint("main", __name__)


@bp.get("/")
@login_required
def index() -> str:
    return render_template("main/index.html")


@bp.post("/ui/sidebar")
@login_required
def toggle_sidebar() -> Response:
    """Collapse or expand the sidebar on wide screens; kept in the session, so every page renders it the same."""
    session["sidebar_collapsed"] = not session.get("sidebar_collapsed", False)
    return redirect(safe_next(request.form.get("next")), 303)


@bp.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
