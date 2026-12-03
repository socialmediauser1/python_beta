"""Password hashing, credential checks and the signed-session helpers."""

import hashlib
import hmac

import bcrypt
from sqlalchemy.orm import Session

from . import crud, models
from .config import settings
from .schemas import BCRYPT_MAX_BYTES

# Compared against when the username does not exist, so a miss costs the same time as a hit.
_DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt()).decode()


def get_password_hash(password: str) -> str:
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > BCRYPT_MAX_BYTES:
        raise ValueError("password longer than 72 bytes")  # schemas reject this first
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    password_bytes = plain_password.encode("utf-8")
    if len(password_bytes) > BCRYPT_MAX_BYTES:
        # bcrypt 5 raises on >72 bytes; no stored password can be that long, so it cannot match.
        bcrypt.checkpw(b"x", _DUMMY_HASH.encode())
        return False
    try:
        return bcrypt.checkpw(password_bytes, hashed_password.encode("utf-8"))
    except ValueError:
        return False


def authenticate_user(session: Session, username: str, password: str) -> models.User | None:
    """Check credentials. Throttling happens before this is called (see app/ratelimit.py)."""
    user = crud.get_user_by_username(session, username)
    if user is None:
        verify_password(password, _DUMMY_HASH)  # same cost as a wrong password
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def password_fingerprint(user: models.User) -> str:
    """Short keyed digest of the password hash and session version, stored in the session.

    Changing the password or logging out (which bumps session_version) changes it, which ends
    every existing session of that user on every replica. The cookie is signed but readable,
    so only an HMAC goes into it.
    """
    material = f"{user.password_hash}|{user.session_version}".encode()
    return hmac.new(settings.secret_key.encode(), material, hashlib.sha256).hexdigest()[:24]


def log_in(request, user: models.User) -> None:
    # Start from an empty session: the CSRF token is rotated too.
    request.session.clear()
    request.session["uid"] = user.id
    request.session["pwfp"] = password_fingerprint(user)


def log_out(request, session: Session, user: models.User | None) -> None:
    """End this session and every other session of the same account (copied cookies included)."""
    if user is not None:
        crud.bump_session_version(session, user)
    request.session.clear()
