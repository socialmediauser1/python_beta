"""Work done once when a replica starts: wait for the database, migrate, seed the admin.

Several replicas can start at the same moment. On PostgreSQL they take turns through a
session-level advisory lock, so exactly one runs the migrations and the admin seeding and
the others find nothing left to do.
"""

import logging
import time
from contextlib import contextmanager
from functools import lru_cache

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from . import crud
from .auth import get_password_hash
from .config import BASE_DIR, settings
from .database import IS_POSTGRES, SessionLocal, engine
from .models import UserRole
from .schemas import UserCreate

log = logging.getLogger("costume.startup")

STARTUP_LOCK_KEY = 0x0C057001  # any constant; shared by every replica
LOCK_TIMEOUT = 120  # seconds a replica waits for another one's migration


def _alembic_config() -> Config:
    return Config(str(BASE_DIR / "alembic.ini"))


@lru_cache(maxsize=1)
def expected_revision() -> str:
    """The newest migration shipped in this image (what /readyz expects the database to have)."""
    return ScriptDirectory.from_config(_alembic_config()).get_current_head()


def wait_for_database(timeout: float) -> None:
    deadline = time.monotonic() + timeout
    delay = 0.5
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            if time.monotonic() + delay > deadline:
                raise RuntimeError(f"Database not reachable after {timeout:.0f}s") from exc
            log.warning("database not reachable yet, retrying in %.1fs", delay)
            time.sleep(delay)
            delay = min(delay * 2, 5)


@contextmanager
def startup_lock(conn):
    """Serialize startup work across replicas (PostgreSQL); a no-op on SQLite."""
    if not IS_POSTGRES:
        yield
        return
    deadline = time.monotonic() + LOCK_TIMEOUT
    while not conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": STARTUP_LOCK_KEY}).scalar():
        conn.commit()
        if time.monotonic() > deadline:
            raise RuntimeError(f"Another replica held the startup lock for more than {LOCK_TIMEOUT}s")
        time.sleep(0.5)
    conn.commit()
    try:
        yield
    finally:
        conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": STARTUP_LOCK_KEY})
        conn.commit()


def migrate(conn) -> None:
    cfg = _alembic_config()
    cfg.attributes["connection"] = conn
    command.upgrade(cfg, "head")
    conn.commit()


def seed_admin() -> None:
    """Create the administrator named by ADMIN_USERNAME / ADMIN_PASSWORD on a fresh install.

    It only acts when the database has no administrator at all and the name is free. It
    never promotes an existing account: otherwise anyone who signed up under that name
    (say, after the real admin renamed theirs) would become admin at the next restart.
    """
    if not settings.admin_username:
        return
    with SessionLocal() as session:
        if crud.count_admins(session) > 0:
            return
        if crud.get_user_by_username(session, settings.admin_username) is not None:
            log.error(
                "no administrator exists and the name %r belongs to a non-admin account: not promoting it; "
                "choose another ADMIN_USERNAME",
                settings.admin_username,
            )
            return
        payload = UserCreate(username=settings.admin_username, password=settings.admin_password, role=UserRole.ADMIN)
        try:
            crud.create_user(session, payload, get_password_hash(payload.password))
        except IntegrityError:  # another process created it first (SQLite has no startup lock)
            return
        log.info("created administrator %s", payload.username)


def current_revision(conn) -> str | None:
    try:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # table missing: nothing migrated yet
        conn.rollback()
        return None


def wait_for_schema(timeout: float) -> None:
    """With RUN_MIGRATIONS=false a separate job migrates; wait for it rather than crash."""
    deadline = time.monotonic() + timeout
    while True:
        with engine.connect() as conn:
            if current_revision(conn) == expected_revision():
                return
        if time.monotonic() > deadline:
            raise RuntimeError(f"Database schema is not at {expected_revision()}: run `alembic upgrade head`")
        log.warning("waiting for the schema migration job")
        time.sleep(2)


def on_startup() -> None:
    wait_for_database(settings.db_startup_timeout)
    if not settings.run_migrations:
        wait_for_schema(settings.db_startup_timeout)
    with engine.connect() as conn, startup_lock(conn):
        if settings.run_migrations:
            migrate(conn)
        seed_admin()
