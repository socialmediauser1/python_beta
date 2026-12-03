import hmac
from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Path, Request, status
from sqlalchemy.orm import Session

from . import crud, models
from .auth import password_fingerprint
from .database import get_session
from .schemas import MAX_DB_INT

# Every {id} in a URL: out-of-range numbers become a 404 instead of a database error.
IdPath = Annotated[int, Path(ge=1, le=MAX_DB_INT)]


def get_optional_user(request: Request, session: Session = Depends(get_session)) -> Optional[models.User]:
    """The signed-in user, or None. Runs once per request (FastAPI caches it) and is
    attached to request.state so templates can show the right navigation."""
    user = None
    uid = request.session.get("uid")
    if isinstance(uid, int) and 1 <= uid <= MAX_DB_INT:
        candidate = crud.get_user(session, uid)
        if candidate is not None and hmac.compare_digest(
            str(request.session.get("pwfp", "")), password_fingerprint(candidate)
        ):
            user = candidate
    if user is None and "uid" in request.session:
        # Deleted user or changed password: end this session.
        request.session.pop("uid", None)
        request.session.pop("pwfp", None)
    request.state.user = user
    return user


def get_current_user_obj(user: Optional[models.User] = Depends(get_optional_user)) -> models.User:
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return user


def require_admin(user: models.User = Depends(get_current_user_obj)) -> models.User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This page is for administrators only.")
    return user


def require_designer(user: models.User = Depends(get_current_user_obj)) -> models.User:
    """Designers and admins build outfits; guests can only browse."""
    if not user.can_design:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Guest accounts can browse but not create outfits."
        )
    return user


def can_manage_outfit(user: models.User, outfit: models.Outfit) -> bool:
    return user.is_admin or outfit.user_id == user.id


def ensure_can_manage_outfit(user: models.User, outfit: models.Outfit) -> None:
    if not can_manage_outfit(user, outfit):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You can only view and change your own outfits."
        )
