from types import SimpleNamespace

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR
from .forms import CSRF_FIELD, csrf_token


def _user_snapshot(request: Request):
    """Plain copy of what templates need, so rendering never touches a closed database session."""
    user = getattr(request.state, "user", None)
    if user is None:
        return None
    try:
        return SimpleNamespace(id=user.id, username=user.username, is_admin=user.is_admin, can_design=user.can_design)
    except Exception:  # detached/expired after a failed transaction
        return None


def _context(request: Request) -> dict:
    return {
        "current_user": _user_snapshot(request),
        "csrf_token": csrf_token(request),
        "csrf_field": CSRF_FIELD,
    }


templates = Jinja2Templates(directory=BASE_DIR / "templates", context_processors=[_context])
