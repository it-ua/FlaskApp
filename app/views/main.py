from flask import Blueprint

bp = Blueprint("main", __name__)


@bp.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
