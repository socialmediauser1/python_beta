"""Authorization, data integrity, error handling and operational endpoints."""

import inspect
import subprocess
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import config, models
from app.config import ConfigError, normalize_database_url
from app.database import SessionLocal
from app.main import app
from app.templating import templates

from .conftest import ADMIN, add_clothing, add_outfit, login, post, set_role, signup, user_id, wipe

ROOT = Path(__file__).resolve().parent.parent


# --- outfits: who can see and change what ----------------------------------


def test_outfit_detail_requires_login_and_ownership(admin, designer, make_client):
    oid = add_outfit(designer, "Dana's secret look")
    anon = make_client()
    assert anon.get(f"/outfits/{oid}", follow_redirects=False).status_code == 303

    stranger = make_client()
    signup(stranger, "sam", "sam-pass-1")
    r = stranger.get(f"/outfits/{oid}")
    assert r.status_code == 403 and "your own outfits" in r.text and "secret" not in r.text

    assert designer.get(f"/outfits/{oid}").status_code == 200
    assert admin.get(f"/outfits/{oid}").status_code == 200


def test_designer_sees_only_own_outfits_and_no_admin_links(designer, make_client):
    add_outfit(designer, "Mine")
    other = make_client()
    signup(other, "otto", "otto-pass-1")
    add_outfit(other, "Not yours")
    page = designer.get("/outfits").text
    assert "Mine" in page and "Not yours" not in page
    assert 'href="/users/' not in page
    assert 'href="/users"' not in designer.get("/").text


def test_designer_cannot_reassign_outfit(designer, make_client):
    oid = add_outfit(designer)
    other = make_client()
    signup(other, "olga", "olga-pass-1")
    r = post(
        designer,
        f"/outfits/{oid}/edit",
        {"name": "Party", "user_id": str(user_id("olga"))},
        token_from=f"/outfits/{oid}/edit",
    )
    assert r.status_code == 303
    with SessionLocal() as s:
        assert s.get(models.Outfit, oid).user_id == user_id("dana")


def test_admin_cannot_assign_outfit_to_missing_user(admin, designer):
    oid = add_outfit(designer)
    for bad in ("4242", "99999999999999999999", "abc"):
        r = post(admin, f"/outfits/{oid}/edit", {"name": "Party", "user_id": bad}, token_from=f"/outfits/{oid}/edit")
        assert r.status_code == 422, bad
    with SessionLocal() as s:
        assert s.get(models.Outfit, oid).user_id == user_id("dana")


def test_admin_can_reassign_and_selection_survives_errors(admin, designer):
    oid = add_outfit(designer)
    uid = user_id("admin")
    r = post(admin, f"/outfits/{oid}/edit", {"name": "x", "user_id": str(uid)}, token_from=f"/outfits/{oid}/edit")
    assert r.status_code == 422
    assert f'value="{uid}" selected' in r.text
    r = post(admin, f"/outfits/{oid}/edit", {"name": "Moved", "user_id": str(uid)}, token_from=f"/outfits/{oid}/edit")
    assert r.status_code == 303
    with SessionLocal() as s:
        assert s.get(models.Outfit, oid).user_id == uid


def test_duplicate_clothing_ids_are_stored_once(admin, designer):
    cid = add_clothing(admin)
    oid = add_outfit(designer, clothing_ids=[cid, cid, cid])
    with SessionLocal() as s:
        count = s.scalar(select(func.count()).select_from(models.OutfitItem).where(models.OutfitItem.outfit_id == oid))
    assert count == 1


def test_outfit_items_unique_constraint(admin, designer):
    cid = add_clothing(admin)
    oid = add_outfit(designer, clothing_ids=[cid])
    with SessionLocal() as s:
        s.add(models.OutfitItem(outfit_id=oid, clothing_id=cid))
        with pytest.raises(IntegrityError):
            s.commit()


def test_editing_outfit_items_keeps_order_and_drops_unknown(admin, designer):
    a, b = add_clothing(admin, "A hat"), add_clothing(admin, "B shoes", "shoes")
    oid = add_outfit(designer, clothing_ids=[a])
    r = post(
        designer,
        f"/outfits/{oid}/edit",
        {"name": "Party", "clothing_ids": [str(b), str(a), "777"]},
        token_from=f"/outfits/{oid}/edit",
    )
    assert r.status_code == 303
    with SessionLocal() as s:
        ids = sorted(i.clothing_id for i in s.get(models.Outfit, oid).items)
    assert ids == sorted([a, b])


def test_deleting_clothing_or_user_cascades(admin, designer):
    cid = add_clothing(admin)
    add_outfit(designer, clothing_ids=[cid])
    assert post(admin, f"/clothes/{cid}/delete", token_from=f"/clothes/{cid}").status_code == 303
    uid = user_id("dana")
    assert post(admin, f"/users/{uid}/delete", token_from=f"/users/{uid}").status_code == 303
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(models.Outfit)) == 0
        assert s.scalar(select(func.count()).select_from(models.OutfitItem)) == 0


# --- users ------------------------------------------------------------------


def test_admin_duplicate_username_is_a_form_error(admin, designer):
    r = post(
        admin, "/users/new", {"username": "dana", "password": "pass-123", "role": "designer"}, token_from="/users/new"
    )
    assert r.status_code == 422 and "already taken" in r.text
    post(
        admin, "/users/new", {"username": "bob", "password": "bob-pass-1", "role": "designer"}, token_from="/users/new"
    )
    uid = user_id("bob")
    r = post(admin, f"/users/{uid}/edit", {"username": "DANA", "role": "designer"}, token_from=f"/users/{uid}/edit")
    assert r.status_code == 422 and "already taken" in r.text


def test_edit_user_without_password_keeps_it_and_changes_role(admin, designer, make_client):
    uid = user_id("dana")
    r = post(
        admin,
        f"/users/{uid}/edit",
        {"username": "dana", "password": "", "role": "admin"},
        token_from=f"/users/{uid}/edit",
    )
    assert r.status_code == 303
    c = make_client()
    from .conftest import login

    assert login(c, "dana", "dana-pass-1").status_code == 303
    assert c.get("/users").status_code == 200  # now an admin


def test_last_admin_cannot_be_deleted_or_demoted(admin):
    uid = user_id("admin")
    r = post(admin, f"/users/{uid}/delete", token_from=f"/users/{uid}")
    assert r.status_code == 409 and "at least one administrator" in r.text
    r = post(admin, f"/users/{uid}/edit", {"username": "admin", "role": "designer"}, token_from=f"/users/{uid}/edit")
    assert r.status_code == 422 and "at least one administrator" in r.text


def test_admin_changing_own_password_stays_logged_in(admin):
    uid = user_id("admin")
    r = post(
        admin,
        f"/users/{uid}/edit",
        {"username": "admin", "password": "brand-new-1", "role": "admin"},
        token_from=f"/users/{uid}/edit",
    )
    assert r.status_code == 303
    assert admin.get("/users").status_code == 200


def test_non_admin_gets_clear_403(designer):
    r = designer.get("/users")
    assert r.status_code == 403 and "administrators only" in r.text


# --- input edge cases ------------------------------------------------------


@pytest.mark.parametrize(
    "path", ["/clothes/99999999999999999999", "/clothes/0", "/clothes/-1", "/outfits/2147483648", "/users/abc"]
)
def test_out_of_range_ids_are_404(admin, path):
    assert admin.get(path).status_code == 404


def test_garbage_session_cookie_does_not_break_login_page(client):
    client.cookies.set("cc_session", "garbage")
    assert client.get("/login").status_code == 200
    client.cookies.set("user_id", "99999999999999999999")
    assert client.get("/login").status_code == 200


def test_clothing_validation_messages(admin):
    r = post(
        admin,
        "/clothes/new",
        {"name": "x", "category": "capes", "image_url": "javascript:alert(1)"},
        token_from="/clothes/new",
    )
    assert r.status_code == 422
    assert "Must be at least 2 characters." in r.text
    assert "Please select one of the options." in r.text
    assert "must start with http" in r.text


def test_html_is_escaped(admin, designer):
    oid = add_outfit(designer, "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in admin.get(f"/outfits/{oid}").text


def test_guest_role_is_read_only(admin, designer):
    oid = add_outfit(designer)
    set_role("dana", models.UserRole.GUEST)
    assert designer.get("/clothes").status_code == 200
    r = designer.get("/outfits/new")
    assert r.status_code == 403 and "Guest accounts" in r.text
    assert post(designer, "/outfits/new", {"name": "Nope"}, token_from="/clothes").status_code == 403
    assert post(designer, f"/outfits/{oid}/delete", token_from="/clothes").status_code == 403
    assert "Create Outfit" not in designer.get("/outfits").text


def test_blank_required_field_says_required(admin):
    r = post(admin, "/clothes/new", {"name": "   ", "category": "hats"}, token_from="/clothes/new")
    assert r.status_code == 422 and "This field is required." in r.text


# --- errors -----------------------------------------------------------------


def test_500_page_renders_for_signed_in_user_after_database_error(designer, monkeypatch):
    from sqlalchemy import text

    from app import crud

    def broken(session, owner_id=None):
        session.execute(text("SELECT * FROM table_that_does_not_exist"))

    monkeypatch.setattr(crud, "list_outfits", broken)
    r = designer.get("/outfits")
    assert r.status_code == 500
    assert "text/html" in r.headers["content-type"] and "unexpected error" in r.text


# --- operations -------------------------------------------------------------


def test_health_endpoints(client):
    r = client.get("/healthz")
    assert r.json()["status"] == "ok" and r.json()["version"]
    assert r.headers["x-served-by"]  # which replica answered
    assert client.get("/health").status_code == 200
    r = client.get("/readyz")
    assert r.status_code == 200 and r.json()["database"] == "up" and r.json()["schema"] == "0001_initial"


def test_readyz_is_503_when_database_is_down(client, monkeypatch):
    import app.main as main

    class Down:
        def connect(self):
            raise OSError("connection refused")

    monkeypatch.setattr(main, "engine", Down())
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json()["database"] == "down"
    assert client.get("/healthz").status_code == 200


def test_readyz_is_503_when_schema_is_behind(client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "expected_revision", lambda: "0002_future")
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json()["expected"] == "0002_future"


def test_health_does_not_touch_the_database(client, monkeypatch):
    from app import dependencies

    def boom(*args, **kwargs):
        raise AssertionError("healthz must not load the user")

    monkeypatch.setattr(dependencies.crud, "get_user", boom)
    client.cookies.set("cc_session", "anything")
    assert client.get("/healthz").status_code == 200


def test_startup_is_idempotent():
    from app.startup import on_startup

    on_startup()
    on_startup()


def test_admin_is_seeded_on_a_fresh_database():
    with SessionLocal() as s:
        user = s.scalar(select(models.User).where(models.User.username == "admin"))
        assert user is not None and user.role == models.UserRole.ADMIN


def test_seed_never_promotes_an_existing_account(make_client):
    from app import crud
    from app.auth import get_password_hash
    from app.schemas import UserCreate
    from app.startup import seed_admin

    wipe()
    # e.g. registered before the operator first set ADMIN_USERNAME=admin
    with SessionLocal() as s:
        crud.create_user(s, UserCreate(username="admin", password="attacker-pass"), get_password_hash("attacker-pass"))
    seed_admin()
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(models.User).where(models.User.role == "admin")) == 0
        assert s.scalar(select(models.User).where(models.User.username == "admin")).role == models.UserRole.DESIGNER


def test_seed_does_nothing_when_an_admin_exists(admin):
    from app.startup import seed_admin

    uid = user_id("admin")
    post(admin, f"/users/{uid}/edit", {"username": "boss", "role": "admin"}, token_from=f"/users/{uid}/edit")
    seed_admin()
    with SessionLocal() as s:
        assert s.scalar(select(models.User).where(models.User.username == "admin")) is None


def test_concurrent_replica_startup(monkeypatch):
    """Four replicas starting together, with migrations on and off (PostgreSQL only)."""
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace

    from sqlalchemy import text

    from app import startup
    from app.database import IS_POSTGRES, engine

    if not IS_POSTGRES:
        pytest.skip("advisory locks are PostgreSQL-only")

    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS outfit_items, outfits, clothes, users, rate_limits, alembic_version"))
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: startup.on_startup(), range(4))) == [None] * 4

    # Migrations run by a separate job: replicas only seed the admin, still exactly once.
    wipe()
    monkeypatch.setattr(startup, "settings", replace(startup.settings, run_migrations=False))
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: startup.on_startup(), range(4))) == [None] * 4
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(models.User)) == 1


def test_concurrent_demotion_keeps_an_administrator(admin, make_client):
    """Two admins demote each other at the same moment."""
    from concurrent.futures import ThreadPoolExecutor

    from app.database import IS_POSTGRES

    if not IS_POSTGRES:
        pytest.skip("guarded by a PostgreSQL advisory lock; SQLite is for single-process local runs")
    from .conftest import csrf

    post(
        admin, "/users/new", {"username": "second", "password": "second-pass", "role": "admin"}, token_from="/users/new"
    )
    other = make_client()
    login(other, "second", "second-pass")
    first_id, second_id = user_id("admin"), user_id("second")
    jobs = [
        (admin, second_id, "second", csrf(admin, f"/users/{second_id}/edit")),
        (other, first_id, "admin", csrf(other, f"/users/{first_id}/edit")),
    ]

    def demote(job):
        c, uid, name, token = job
        return c.post(
            f"/users/{uid}/edit", data={"username": name, "role": "designer", "csrf_token": token}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(demote, jobs))
    with SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(models.User).where(models.User.role == "admin")) >= 1


def test_only_health_endpoints_are_async():
    # bcrypt and database calls must run in the thread pool, so page routes are plain def;
    # /healthz is async so it answers even when every thread is busy.
    for route in app.routes:
        if isinstance(route, APIRoute):
            expected_async = route.path in {"/healthz", "/health"}
            assert inspect.iscoroutinefunction(route.endpoint) == expected_async, route.path


def test_templates_and_static_do_not_depend_on_working_directory():
    for path in templates.env.loader.searchpath:
        assert Path(path).is_absolute()


def test_sessions_work_across_separate_replica_processes(tmp_path):
    """Two real uvicorn processes sharing SECRET_KEY and the database accept each other's
    cookies; a third with a different key does not."""
    import os
    import re
    import socket
    import sys
    import time

    import httpx2 as httpx

    from app.config import settings

    def free_port():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def start(secret):
        port = free_port()
        env = dict(os.environ, SECRET_KEY=secret, DATABASE_URL=settings.database_url.render_as_string(False))
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--log-level", "warning"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/readyz").status_code == 200:
                    return proc, f"http://127.0.0.1:{port}"
            except httpx.HTTPError:
                pass
            time.sleep(0.3)
        proc.kill()
        raise RuntimeError("replica did not start")

    shared = os.environ["SECRET_KEY"]
    replicas = [start(shared), start(shared), start("a-completely-different-secret-key-0123456789")]
    try:
        (_, a), (_, b), (_, rogue) = replicas
        with httpx.Client(base_url=a) as ca:
            token = re.search(r'name="csrf_token" value="([^"]+)"', ca.get("/login").text).group(1)
            r = ca.post("/login", data={"username": ADMIN[0], "password": ADMIN[1], "csrf_token": token})
            assert r.status_code == 303
            cookie = ca.cookies.get("cc_session")
        assert httpx.get(f"{b}/users", cookies={"cc_session": cookie}).status_code == 200
        assert httpx.get(f"{rogue}/users", cookies={"cc_session": cookie}).status_code == 303
    finally:
        for proc, _ in replicas:
            proc.terminate()
            proc.wait(timeout=10)


# --- configuration -----------------------------------------------------------


@pytest.mark.parametrize(
    "raw, driver, database",
    [
        ("postgres://u:p@db:5432/app", "postgresql+psycopg", "app"),
        ("postgresql://u:p@db/app", "postgresql+psycopg", "app"),
        ("postgresql+psycopg2://u:p@db/app", "postgresql+psycopg", "app"),
        ("sqlite:///:memory:", "sqlite", ":memory:"),
        ("sqlite:///./data/costume", "sqlite", "./data/costume"),
    ],
)
def test_database_url_normalization(raw, driver, database):
    url = normalize_database_url(raw)
    assert url.drivername == driver and url.database == database


def test_unsupported_database_is_rejected():
    with pytest.raises(ConfigError):
        normalize_database_url("mysql://u:p@db/app")


def test_production_is_the_default_and_requires_database_url_and_secret(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)  # not set at all = production
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        config.load_settings()
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@db/app")
    monkeypatch.setenv("SECRET_KEY", "")
    with pytest.raises(ConfigError, match="SECRET_KEY"):
        config.load_settings()
    monkeypatch.setenv("SECRET_KEY", "short")
    with pytest.raises(ConfigError, match="32"):
        config.load_settings()
    monkeypatch.setenv("SECRET_KEY", "k" * 40)
    s = config.load_settings()
    assert s.is_production and s.cookie_secure is True


def test_session_cookie_is_secure_when_configured():
    from starlette.middleware.sessions import SessionMiddleware

    options = next(m.kwargs for m in app.user_middleware if m.cls is SessionMiddleware)
    assert options["https_only"] == config.settings.cookie_secure
    assert options["same_site"] == "lax"


def test_invalid_admin_password_is_not_echoed(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "Sec!")
    with pytest.raises(ConfigError) as exc:
        config.load_settings()
    assert "Sec!" not in str(exc.value)


def test_env_file_does_not_override_real_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=sqlite:///from-dotenv.db\nLOG_LEVEL=DEBUG\n")
    monkeypatch.setenv("DATABASE_URL", "postgresql://from-orchestrator/app")
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    config.load_env_file(env_file)
    s = config.load_settings()
    assert s.database_url.host == "from-orchestrator"  # real environment wins
    assert s.log_level == "DEBUG"  # .env fills in what is missing


def test_no_secrets_or_databases_anywhere_in_git_history():
    try:
        out = subprocess.run(
            ["git", "log", "--all", "--name-only", "--format="], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
        out += subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    tracked = set(out.split())
    assert ".env" not in tracked
    assert not [f for f in tracked if f.endswith((".db", ".sqlite", ".sqlite3"))]


def test_database_url_from_parts(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DB_HOST", "postgres")
    monkeypatch.setenv("DB_NAME", "costume")
    monkeypatch.setenv("DB_USER", "costume")
    monkeypatch.setenv("DB_PASSWORD", "p@ss/word:1")  # characters that need escaping
    url = config.load_settings().database_url
    assert url.drivername == "postgresql+psycopg" and url.host == "postgres" and url.port == 5432
    assert url.password == "p@ss/word:1"
    monkeypatch.delenv("DB_PASSWORD")
    with pytest.raises(ConfigError, match="DB_PASSWORD"):
        config.load_settings()


def test_status_page_is_public(client):
    r = client.get("/status")
    assert r.status_code == 200 and "Live backend view" in r.text
