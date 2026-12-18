from flask import Blueprint, redirect, render_template, request, session
from flask_login import current_user, login_required
from werkzeug.wrappers import Response

from app.services.user import pending_invitations, recent_sign_ins, reset_requests, user_counts
from app.views.auth import safe_next

bp = Blueprint("main", __name__)

DASHBOARD_LIST_LENGTH = 5


@bp.get("/")
@login_required
def index() -> str:
    """Dashboard: account figures and who needs attention for administrators, the own account for others."""
    if not current_user.is_admin:
        return render_template("main/index.html")
    return render_template(
        "main/index.html",
        counts=user_counts(),
        reset_requests=reset_requests(DASHBOARD_LIST_LENGTH),
        invitations=pending_invitations(DASHBOARD_LIST_LENGTH),
        sign_ins=recent_sign_ins(DASHBOARD_LIST_LENGTH),
    )


@bp.post("/ui/sidebar")
@login_required
def toggle_sidebar() -> Response:
    """Collapse or expand the sidebar on wide screens; kept in the session, so every page renders it the same."""
    session["sidebar_collapsed"] = not session.get("sidebar_collapsed", False)
    return redirect(safe_next(request.form.get("next")), 303)


@bp.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
