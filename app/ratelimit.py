"""Fixed-window rate limits stored in the database, so every replica sees the same counts.

Each check is one atomic INSERT ... ON CONFLICT DO UPDATE ... RETURNING, so parallel
requests cannot slip past the limit, and the attempt is counted *before* any password is
checked. Keys include the client address, so nobody can lock another person out of their
account from elsewhere.
"""

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from .database import IS_POSTGRES
from .models import RateLimit


@dataclass(frozen=True)
class Limit:
    name: str
    max_hits: int
    window: timedelta


LOGIN_PER_ACCOUNT = Limit("login", 5, timedelta(minutes=5))  # per client address + username
LOGIN_PER_ADDRESS = Limit("login-ip", 30, timedelta(minutes=5))  # per client address, any username
SIGNUP_PER_ADDRESS = Limit("signup-ip", 10, timedelta(hours=1))


def client_address(request) -> str:
    # With ProxyHeadersMiddleware (app/main.py) this is the real client behind the load balancer.
    return request.client.host if request.client else "unknown"


def _key(limit: Limit, *parts: str) -> str:
    return ":".join((limit.name, *parts))[:200]


def hit(session: Session, limit: Limit, *parts: str) -> bool:
    """Count one attempt. Returns False when the limit for this window is exceeded."""
    now = datetime.now(timezone.utc)
    expired = RateLimit.window_started < now - limit.window
    insert = pg_insert if IS_POSTGRES else sqlite_insert
    stmt = insert(RateLimit).values(key=_key(limit, *parts), hits=1, window_started=now)
    excluded = stmt.excluded
    stmt = stmt.on_conflict_do_update(
        index_elements=[RateLimit.key],
        set_={
            "hits": case((expired, 1), else_=RateLimit.hits + 1),
            "window_started": case((expired, excluded.window_started), else_=RateLimit.window_started),
        },
    ).returning(RateLimit.hits)
    hits = session.execute(stmt).scalar_one()
    if random.random() < 0.01:
        session.execute(delete(RateLimit).where(RateLimit.window_started < now - timedelta(days=1)))
    session.commit()
    return hits <= limit.max_hits


def reset(session: Session, limit: Limit, *parts: str) -> None:
    session.execute(delete(RateLimit).where(RateLimit.key == _key(limit, *parts)))
    session.commit()
