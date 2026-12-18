"""View decorators (the "View Decorators" pattern of the Flask documentation)."""

from collections.abc import Callable
from functools import wraps

from flask import abort
from flask_login import current_user


def admin_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Administrators only, others get 403. Put it under @login_required, which sends anonymous users to sign in."""

    @wraps(view)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        if not (current_user.is_authenticated and current_user.is_admin):
            abort(403)
        return view(*args, **kwargs)

    return wrapped
