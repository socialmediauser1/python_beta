"""Test setup. Uses a throwaway SQLite file by default; set TEST_DATABASE_URL to run the same
tests against PostgreSQL (CI does both). The database is emptied before and after every test."""

import os
import re
import tempfile
from pathlib import Path

import pytest

_tmpdir = tempfile.mkdtemp(prefix="costume-tests-")
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{Path(_tmpdir, 'test.db').as_posix()}"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-1234567890"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin-pass-1"
os.environ["COOKIE_SECURE"] = "false"
os.environ["TRUSTED_PROXIES"] = "*"  # lets tests choose their client address with X-Forwarded-For

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app import crud, models  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.startup import seed_admin  # noqa: E402

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')
ADMIN = ("admin", "admin-pass-1")
TABLES = (models.OutfitItem, models.Outfit, models.Clothing, models.User, models.RateLimit)


def wipe() -> None:
    with SessionLocal() as s:
        for table in TABLES:
            s.execute(delete(table))
        s.commit()


@pytest.fixture(scope="session")
def _started_app():
    with TestClient(app) as client:  # runs startup: wait for DB, migrate, seed admin
        yield client


@pytest.fixture(autouse=True)
def clean_db(_started_app):
    wipe()
    seed_admin()
    yield
    wipe()


_next_address = iter(range(1, 60000))


@pytest.fixture
def make_client(_started_app):
    """Each client gets its own client address (via X-Forwarded-For), like separate visitors."""
    clients = []

    def factory(address: str | None = None) -> TestClient:
        n = next(_next_address)
        c = TestClient(app, raise_server_exceptions=False)
        c.headers["X-Forwarded-For"] = address or f"10.{n // 65536 % 256}.{n // 256 % 256}.{n % 256}"
        clients.append(c)
        return c

    yield factory
    for c in clients:
        c.close()


@pytest.fixture
def client(make_client):
    return make_client()


def csrf(client: TestClient, path: str = "/login") -> str:
    match = CSRF_RE.search(client.get(path).text)
    assert match, f"no CSRF token on {path}"
    return match.group(1)


def post(client: TestClient, path: str, data: dict | None = None, token_from: str = "/login"):
    data = dict(data or {})
    data.setdefault("csrf_token", csrf(client, token_from))
    return client.post(path, data=data, follow_redirects=False)


def login(client: TestClient, username: str, password: str):
    return post(client, "/login", {"username": username, "password": password})


def signup(client: TestClient, username: str, password: str):
    return post(client, "/signup", {"username": username, "password": password}, token_from="/signup")


@pytest.fixture
def admin(make_client):
    c = make_client()
    assert login(c, *ADMIN).status_code == 303
    return c


@pytest.fixture
def designer(make_client):
    c = make_client()
    assert signup(c, "dana", "dana-pass-1").status_code == 303
    return c


def add_clothing(admin_client: TestClient, name: str = "Red hat", category: str = "hats") -> int:
    r = post(admin_client, "/clothes/new", {"name": name, "category": category}, token_from="/clothes/new")
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def add_outfit(c: TestClient, name: str = "Party", clothing_ids=()) -> int:
    r = post(
        c, "/outfits/new", {"name": name, "clothing_ids": [str(i) for i in clothing_ids]}, token_from="/outfits/new"
    )
    assert r.status_code == 303, r.text
    return int(r.headers["location"].rsplit("/", 1)[1])


def user_id(username: str) -> int:
    with SessionLocal() as s:
        return crud.get_user_by_username(s, username).id


def set_role(username: str, role: models.UserRole) -> None:
    with SessionLocal() as s:
        crud.get_user_by_username(s, username).role = role
        s.commit()
