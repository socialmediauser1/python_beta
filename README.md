# Costume Constructor

An outfit builder: administrators keep a catalog of clothing, designers sign up and combine
catalog items into outfits. Server-rendered FastAPI app with PostgreSQL (or SQLite for
quick local runs).

## Features

| Area | Who | What |
|---|---|---|
| Catalog (`/clothes`) | everyone can browse; admins add, edit, delete | name, category (top, bottom, shoes, hats), colour, size, description, image URL |
| Outfits (`/outfits`) | designers and admins | create outfits from catalog items; designers see and change only their own, admins see all and can reassign. Guests (a role an admin can set) can browse but not create |
| Users (`/users`) | admins | add users, change username, role or password, delete (the last admin cannot be removed or demoted) |
| Accounts | everyone | sign up (always as a designer), log in, log out |

## Security model

- **Sessions:** a signed cookie (`cc_session`, Starlette `SessionMiddleware`) holding the user id and an
  HMAC of the password hash and a per-user session version. Changing the password or logging out ends every
  session of that account, copied cookies included. Any replica with the same `SECRET_KEY` accepts the cookie —
  no server-side session store needed.
- **CSRF:** every form carries a per-session token that is checked on every POST.
- **Passwords:** bcrypt; 6 characters to 72 bytes, taken exactly as typed. Usernames are lowercase and unique.
- **Rate limits** (counted in the database, so they hold across replicas, and counted *before* the password is
  checked, so parallel guesses cannot exceed them): 5 login attempts per client address and username and 30 per
  address in 5 minutes, 10 sign-ups per address per hour. Limits are per address, so nobody can lock another
  person out of their account. Unknown usernames cost the same bcrypt time as wrong passwords. For a public
  deployment add a limit at the load balancer or WAF as well.
- **Authorization:** catalog and user management need the admin role; outfits are visible only to their owner and
  admins.
- **Admin bootstrap:** `ADMIN_USERNAME`/`ADMIN_PASSWORD` create the first admin on a database that has none. An
  existing account is never promoted, and the name is reserved at sign-up.

## Configuration

All configuration comes from environment variables (see [.env.example](.env.example)). A local `.env` file is
read for convenience but never overrides variables that are already set.

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `production` | production refuses to start without `DATABASE_URL` and a `SECRET_KEY` of 32+ characters; use `development` locally |
| `DATABASE_URL` | SQLite file `costume.db` (development only) | `postgresql://user:pass@host:5432/db` (also `postgres://`) |
| `SECRET_KEY` | random per process (development only) | signs sessions; **every replica must share it** |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | — | creates the first admin when the database has none (never promotes an existing account) |
| `COOKIE_SECURE` | `true` in production | the session cookie is only sent over HTTPS, so **sign-in fails on a plain-HTTP site**; set `false` only for an HTTP-only demo |
| `TRUSTED_PROXIES` | `127.0.0.1` | addresses whose `X-Forwarded-For`/`-Proto` are trusted, e.g. the load balancer's subnet range or `*` |
| `SESSION_MAX_AGE` | `604800` (7 days) | seconds |
| `RUN_MIGRATIONS` | `true` | run `alembic upgrade head` at startup |
| `DB_STARTUP_TIMEOUT` | `30` | seconds to wait for the database before exiting with an error |
| `LOG_LEVEL` | `INFO` | |

## Run locally

Needs Python 3.12+.

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                               # set ADMIN_PASSWORD (and SECRET_KEY)
uvicorn app.main:app --reload
```

Open http://localhost:8000 and log in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.

Behind a load balancer set `TRUSTED_PROXIES` to the balancer's address range: the app then takes the client
address (used by the rate limits and logs) and the original scheme (used in redirects) from the
`X-Forwarded-*` headers. The app does this itself, so it works however the server is started.

## Health endpoints

| Path | Meaning | Use for |
|---|---|---|
| `/healthz` (also `/health`) | the process answers; never touches the database | liveness probe |
| `/readyz` | the database answers and has this release's schema; 503 otherwise | readiness probe / load balancer target health |

Startup can take a while (waiting for the database, or for another replica's migration), and the port opens only
after it finishes, so give Kubernetes a `startupProbe` on `/healthz` with a generous failure threshold.

## Database and migrations

The schema is managed by Alembic (`migrations/`). Each replica runs `alembic upgrade head` and the admin
bootstrap at startup inside a PostgreSQL advisory lock, so replicas that start together take turns and only the
first one changes anything. To run migrations as a separate step instead (for example a Kubernetes Job), set
`RUN_MIGRATIONS=false` on the app (replicas then wait for the schema before starting) and run:

```bash
alembic upgrade head
alembic revision --autogenerate -m "describe the change"   # after editing app/models.py
```

If a database is unreachable at startup the process waits up to `DB_STARTUP_TIMEOUT` seconds, then exits with
an error instead of serving traffic it cannot handle.

Only new databases are supported: the 2025 beta created its tables without Alembic and is not upgraded in place.

## Tests

```bash
pytest                                                          # SQLite
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/test pytest   # PostgreSQL (tables are emptied!)
```

The suite covers sessions and CSRF, password edge cases, authorization per role, data integrity (cascades,
duplicates, unknown ids), health endpoints, configuration parsing and concurrent startup on PostgreSQL.

## Project layout

```
app/
  main.py          app, middleware, error pages, health endpoints
  config.py        settings from environment variables
  database.py      engine and sessions
  startup.py       wait for the database, migrate (with a lock), seed the admin
  models.py        SQLAlchemy models
  schemas.py       pydantic validation
  crud.py          database operations
  auth.py          password hashing, login lockout, session helpers
  dependencies.py  current user, admin and ownership checks
  forms.py         form parsing, CSRF, validation messages
  templating.py    Jinja2 setup
  routers/         auth, clothes, outfits, users
migrations/        Alembic
templates/, static/
tests/
```
