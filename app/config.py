"""Application settings, read once from environment variables.

A local `.env` file is loaded for development convenience, but it never overrides
variables that are already set (in a container the orchestrator's values win).

The default is APP_ENV=production: forgetting to set it fails loudly at startup instead
of quietly giving every replica its own random SECRET_KEY or its own SQLite file.
"""

import logging
import os
import re
import secrets
import socket
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

BASE_DIR = Path(__file__).resolve().parent.parent

log = logging.getLogger("costume")

USERNAME_RE = re.compile(r"^[a-z0-9_.-]{3,100}$")


class ConfigError(RuntimeError):
    pass


def load_env_file(path: Path = BASE_DIR / ".env") -> None:
    """Read a local .env file without overriding variables that are already set."""
    load_dotenv(path, override=False)


def _bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(raw: str) -> URL:
    """Parse DATABASE_URL and pin the PostgreSQL driver to psycopg 3.

    Accepts postgres://, postgresql://, postgresql+psycopg2:// (as hosting providers
    hand them out) and any sqlite URL, including sqlite:///:memory:.
    """
    url = make_url(raw)
    backend = url.get_backend_name()
    if backend in {"postgres", "postgresql"}:
        return url.set(drivername="postgresql+psycopg")
    if backend == "sqlite":
        return url
    raise ConfigError(f"Unsupported database backend {backend!r}; use PostgreSQL or SQLite")


@dataclass(frozen=True)
class Settings:
    app_env: str
    database_url: URL
    secret_key: str
    cookie_secure: bool
    session_max_age: int
    admin_username: str | None
    admin_password: str | None
    run_migrations: bool
    db_startup_timeout: float
    trusted_proxies: str
    instance_name: str
    log_level: str

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def _database_url_from_parts() -> str | None:
    """Build a PostgreSQL URL from DB_HOST/DB_PORT/DB_NAME/DB_USER/DB_PASSWORD.

    Lets Kubernetes keep host and name in a ConfigMap and only user and password in a
    Secret. URL.create escapes special characters in the password.
    """
    host = os.getenv("DB_HOST", "").strip()
    if not host:
        return None
    missing = [n for n in ("DB_NAME", "DB_USER", "DB_PASSWORD") if not os.getenv(n)]
    if missing:
        raise ConfigError(f"DB_HOST is set, so {', '.join(missing)} must be set too")
    url = URL.create(
        "postgresql+psycopg",
        username=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        host=host,
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.environ["DB_NAME"],
    )
    return url.render_as_string(hide_password=False)


def _admin_from_env() -> tuple[str | None, str | None]:
    username = os.getenv("ADMIN_USERNAME", "").strip().lower() or None
    password = os.getenv("ADMIN_PASSWORD") or None
    if bool(username) != bool(password):
        raise ConfigError("Set both ADMIN_USERNAME and ADMIN_PASSWORD, or neither")
    if username and not USERNAME_RE.match(username):
        raise ConfigError("ADMIN_USERNAME must be 3-100 characters: lowercase letters, digits, dot, dash, underscore")
    # Never echo the password itself: this message ends up in container logs.
    if password and not (len(password) >= 6 and len(password.encode("utf-8")) <= 72):
        raise ConfigError("ADMIN_PASSWORD must be at least 6 characters and at most 72 bytes")
    return username, password


def load_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "production").strip().lower()
    if app_env not in {"development", "production", "test"}:
        raise ConfigError("APP_ENV must be development, production or test")
    production = app_env == "production"

    raw_url = os.getenv("DATABASE_URL", "").strip() or _database_url_from_parts()
    if not raw_url:
        if production:
            raise ConfigError(
                "DATABASE_URL (or DB_HOST, DB_NAME, DB_USER, DB_PASSWORD) is required; "
                "set APP_ENV=development to use a local SQLite file"
            )
        raw_url = f"sqlite:///{(BASE_DIR / 'costume.db').as_posix()}"

    secret_key = os.getenv("SECRET_KEY", "").strip()
    if not secret_key:
        if production:
            raise ConfigError("SECRET_KEY is required: every replica must share the same value")
        secret_key = secrets.token_urlsafe(32)
        log.warning("SECRET_KEY is not set: using a random key, sessions end when this process stops")
    elif production and len(secret_key) < 32:
        raise ConfigError("SECRET_KEY must be at least 32 characters")

    admin_username, admin_password = _admin_from_env()

    return Settings(
        app_env=app_env,
        database_url=normalize_database_url(raw_url),
        secret_key=secret_key,
        cookie_secure=_bool("COOKIE_SECURE", production),
        session_max_age=int(os.getenv("SESSION_MAX_AGE", str(7 * 24 * 3600))),
        admin_username=admin_username,
        admin_password=admin_password,
        run_migrations=_bool("RUN_MIGRATIONS", True),
        db_startup_timeout=float(os.getenv("DB_STARTUP_TIMEOUT", "30")),
        trusted_proxies=os.getenv("TRUSTED_PROXIES", "127.0.0.1").strip(),
        # Shown in the X-Served-By header: EC2 instance id + AZ, or the pod name.
        instance_name=os.getenv("INSTANCE_NAME", "").strip() or socket.gethostname(),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )


load_env_file()
settings = load_settings()
