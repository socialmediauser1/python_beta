"""Sessions, login, sign-up, CSRF, rate limits and password handling."""

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app import forms, models
from app.database import SessionLocal

from .conftest import ADMIN, csrf, login, post, signup, user_id

# --- sessions ----------------------------------------------------------------


def test_forged_user_id_cookie_is_ignored(client):
    # The old app trusted a plain user_id cookie; only the signed session counts now.
    client.cookies.set("user_id", "1")
    r = client.get("/users", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_tampered_session_cookie_is_rejected(admin, make_client):
    stolen = admin.cookies.get("cc_session")
    other = make_client()
    other.cookies.set("cc_session", stolen[:-3] + ("AAA" if not stolen.endswith("AAA") else "BBB"))
    assert other.get("/users", follow_redirects=False).status_code == 303


def test_password_change_ends_other_sessions(admin, make_client):
    victim = make_client()
    signup(victim, "vera", "vera-pass-1")
    uid = user_id("vera")
    r = post(
        admin,
        f"/users/{uid}/edit",
        {"username": "vera", "password": "new-pass-22", "role": "designer"},
        token_from=f"/users/{uid}/edit",
    )
    assert r.status_code == 303
    assert victim.get("/outfits", follow_redirects=False).status_code == 303


def test_logout_revokes_copied_cookies(make_client):
    laptop = make_client()
    signup(laptop, "lena", "lena-pass-1")
    copied = make_client()
    copied.cookies.set("cc_session", laptop.cookies.get("cc_session"))
    assert copied.get("/outfits").status_code == 200
    assert post(laptop, "/logout", token_from="/").status_code == 303
    assert laptop.get("/outfits", follow_redirects=False).status_code == 303
    assert copied.get("/outfits", follow_redirects=False).status_code == 303  # replay after logout fails


def test_deleted_user_session_is_dropped(admin, make_client):
    c = make_client()
    signup(c, "gone", "gone-pass-1")
    uid = user_id("gone")
    assert post(admin, f"/users/{uid}/delete", token_from=f"/users/{uid}").status_code == 303
    assert c.get("/", follow_redirects=False).headers["location"] == "/login"


# --- CSRF -----------------------------------------------------------------------


def test_post_without_or_with_wrong_csrf_token_is_rejected(admin):
    assert admin.post("/clothes/new", data={"name": "Hat", "category": "hats"}).status_code == 403
    assert admin.post("/clothes/new", data={"name": "Hat", "category": "hats", "csrf_token": "nope"}).status_code == 403
    assert admin.post("/logout", data={}).status_code == 403


def test_csrf_token_rotates_on_login(client):
    before = csrf(client)
    login(client, *ADMIN)
    assert csrf(client, "/") != before


def test_secure_cookie_over_http_is_explained_in_the_log(client, monkeypatch, caplog):
    monkeypatch.setattr(forms, "settings", replace(forms.settings, cookie_secure=True))
    with caplog.at_level(logging.WARNING, logger="costume.forms"):
        client.post("/login", data={"username": "a", "password": "b"})
    assert "COOKIE_SECURE is on" in caplog.text


def test_https_from_proxy_is_trusted(make_client):
    c = make_client()
    c.headers["X-Forwarded-Proto"] = "https"
    r = c.get("/clothes/", follow_redirects=False)  # trailing-slash redirect builds an absolute URL
    assert r.status_code == 307 and r.headers["location"].startswith("https://")


# --- passwords and usernames --------------------------------------------------------


def test_login_with_very_long_password_is_401_not_500(client):
    signup(client, "longpw", "short-pass-1")
    post(client, "/logout", token_from="/")
    assert login(client, "longpw", "x" * 200).status_code == 401


def test_signup_rejects_password_over_72_bytes(client):
    r = signup(client, "toolong", "a" * 80)
    assert r.status_code == 422 and "72 bytes" in r.text
    assert signup(client, "toolong", "ж" * 40).status_code == 422  # 40 Cyrillic letters = 80 bytes


def test_72_byte_password_round_trips(client):
    pw = "p" * 72
    assert signup(client, "edge", pw).status_code == 303
    post(client, "/logout", token_from="/")
    assert login(client, "edge", pw).status_code == 303


def test_password_is_not_stripped(client):
    assert signup(client, "spacey", " secret1 ").status_code == 303
    post(client, "/logout", token_from="/")
    assert login(client, "spacey", "secret1").status_code == 401
    assert login(client, "spacey", " secret1 ").status_code == 303


def test_usernames_are_case_insensitive(client, make_client):
    assert signup(client, "Alice", "alice-pass-1").status_code == 303
    r = signup(make_client(), "ALICE", "other-pass-1")
    assert r.status_code == 422 and "already taken" in r.text
    assert login(make_client(), "aLiCe", "alice-pass-1").status_code == 303


def test_signup_cannot_choose_admin_role(client):
    data = {"username": "sneaky", "password": "sneaky-pass", "role": "admin"}
    assert post(client, "/signup", data, token_from="/signup").status_code == 303
    with SessionLocal() as s:
        user = s.scalar(select(models.User).where(models.User.username == "sneaky"))
        assert user.role == models.UserRole.DESIGNER


def test_configured_admin_name_is_reserved_at_signup(admin, make_client):
    uid = user_id("admin")
    post(admin, f"/users/{uid}/edit", {"username": "boss", "role": "admin"}, token_from=f"/users/{uid}/edit")
    r = signup(make_client(), "admin", "attacker-pass")
    assert r.status_code == 422 and "already taken" in r.text


def test_nul_byte_is_rejected_not_500(client, designer):
    r = post(client, "/login", {"username": "ad\x00min", "password": "x"})
    assert r.status_code == 400
    r = post(designer, "/outfits/new", {"name": "bad\x00name"}, token_from="/outfits/new")
    assert r.status_code == 400


def test_friendly_validation_messages(client):
    r = signup(client, "ab", "123")
    assert "Must be at least 3 characters." in r.text and "Must be at least 6 characters." in r.text
    assert "lowercase letters" in signup(client, "bad name!", "good-pass-1").text
    assert "This field is required." in signup(client, "   ", "good-pass-1").text


# --- rate limits -------------------------------------------------------------------


def test_login_is_limited_per_address_and_account(make_client):
    owner = make_client("192.0.2.10")
    signup(owner, "target", "target-pass-1")
    post(owner, "/logout", token_from="/")
    attacker = make_client("198.51.100.7")
    for _ in range(5):
        assert login(attacker, "target", "wrong-pass").status_code == 401
    assert login(attacker, "target", "target-pass-1").status_code == 429  # even the right password
    # The attacker cannot lock the owner out from elsewhere.
    assert login(owner, "target", "target-pass-1").status_code == 303


def test_parallel_guesses_cannot_exceed_the_limit(make_client):
    signup(make_client(), "victim", "victim-pass-1")
    attacker = make_client("203.0.113.5")
    token = csrf(attacker)

    def guess(i):
        return attacker.post(
            "/login", data={"username": "victim", "password": f"guess-{i}", "csrf_token": token}
        ).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(guess, range(10)))
    assert codes.count(401) <= 5 and codes.count(429) >= 5


def test_limit_window_expires(make_client):
    c = make_client("192.0.2.20")
    for _ in range(6):
        login(c, "admin", "wrong-pass")
    assert login(c, *ADMIN).status_code == 429
    with SessionLocal() as s:
        s.execute(update(models.RateLimit).values(window_started=datetime.now(UTC) - timedelta(minutes=6)))
        s.commit()
    assert login(c, *ADMIN).status_code == 303


def test_successful_login_resets_the_account_counter(make_client):
    c = make_client("192.0.2.30")
    for _ in range(4):
        login(c, "admin", "wrong-pass")
    assert login(c, *ADMIN).status_code == 303
    post(c, "/logout", token_from="/")
    for _ in range(4):
        assert login(c, "admin", "wrong-pass").status_code == 401


def test_unknown_user_and_wrong_password_look_the_same(client):
    a = login(client, "nobody-here", "whatever1")
    b = login(client, "admin", "wrong-pass")
    assert a.status_code == b.status_code == 401
    assert "Invalid username or password" in a.text and "Invalid username or password" in b.text


def test_signup_is_limited_per_address(make_client):
    c = make_client("192.0.2.40")
    codes = [signup(c, f"bulk{i}", "bulk-pass-1").status_code for i in range(11)]
    assert codes[:10] == [303] * 10 and codes[10] == 429
