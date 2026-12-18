from flask import Blueprint, render_template
from flask_login import login_required

bp = Blueprint("main", __name__)


@bp.get("/")
@login_required
def index() -> str:
    return render_template("main/index.html")


@bp.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
