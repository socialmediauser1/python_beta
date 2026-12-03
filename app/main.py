import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from . import models
from .config import BASE_DIR, settings
from .database import engine
from .dependencies import get_optional_user
from .routers import auth, clothes, outfits, users
from .startup import current_revision, expected_revision, on_startup
from .templating import templates

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("costume")
APP_VERSION = os.getenv("APP_VERSION", "dev")[:12]  # set by the image build to the git commit


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Errors here stop the process on purpose: a replica that cannot reach or migrate the
    # database must not start taking traffic.
    await run_in_threadpool(on_startup)
    if settings.cookie_secure:
        log.info("COOKIE_SECURE is on: the site must be reached over HTTPS or sign-in will not work")
    yield
    engine.dispose()


app = FastAPI(title="Costume Constructor", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="cc_session",
    max_age=settings.session_max_age,
    same_site="lax",
    https_only=settings.cookie_secure,
)


class ServedByMiddleware:
    """Adds X-Served-By (instance id + AZ, or pod name) to every response, so failover is
    visible from outside: the status page and tools/failover_probe.py colour answers by it."""

    def __init__(self, app):
        self.app = app
        self.header = (b"x-served-by", settings.instance_name.encode())

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append(self.header)
            await send(message)

        await self.app(scope, receive, send_with_header)


app.add_middleware(ServedByMiddleware)
# Added last = runs first: take the client address and scheme from X-Forwarded-* headers, but
# only when they come from a trusted proxy (TRUSTED_PROXIES, e.g. the VPC range of the ALB).
app.add_middleware(ProxyHeadersMiddleware, trusted_hosts=settings.trusted_proxies)

# Pages load the signed-in user once per request (FastAPI caches the dependency); the
# health endpoints below deliberately do not.
_page_deps = [Depends(get_optional_user)]

app.include_router(clothes.router, dependencies=_page_deps)
app.include_router(outfits.router, dependencies=_page_deps)
app.include_router(users.router, dependencies=_page_deps)
app.include_router(auth.router, dependencies=_page_deps)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


def _error_page(request: Request, code: int, title: str, message: str):
    return templates.TemplateResponse(
        request,
        "errors/error.html",
        {"page_title": title, "error_code": code, "error_message": message},
        status_code=code,
    )


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return templates.TemplateResponse(request, "errors/404.html", {"page_title": "Not Found"}, status_code=404)
    if exc.status_code == 401:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    if exc.status_code == 403:
        return _error_page(request, 403, "Access Denied", str(exc.detail))
    return _error_page(request, exc.status_code, "Error", str(exc.detail))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # The only request parameters validated by FastAPI are ids in the URL (forms are
    # validated by the routes), so an invalid one means "no such page".
    return templates.TemplateResponse(request, "errors/404.html", {"page_title": "Not Found"}, status_code=404)


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    # The request's database session is gone (possibly mid-rollback): render without the user.
    request.state.user = None
    return _error_page(request, 500, "Error", "An unexpected error occurred. Please try again later.")


@app.get("/", response_class=HTMLResponse)
def home(request: Request, user: models.User | None = Depends(get_optional_user)):
    if user is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    return templates.TemplateResponse(request, "home.html", {"page_title": "Home"})


@app.get("/status", response_class=HTMLResponse)
def status_page(request: Request, user: models.User | None = Depends(get_optional_user)):
    """Public page that polls /healthz and shows which backend answers: the failover demo."""
    return templates.TemplateResponse(request, "status.html", {"page_title": "Service status"})


@app.get("/healthz", response_class=JSONResponse)
@app.get("/health", response_class=JSONResponse, include_in_schema=False)
async def healthz():
    """Liveness: the process answers. Async and database-free, so it still answers when every
    worker thread is stuck waiting for a slow database (and the pod is not killed for that)."""
    return {"status": "ok", "version": APP_VERSION}


@app.get("/readyz", response_class=JSONResponse)
def readyz():
    """Readiness: the database answers and has this release's schema. Send traffic only on 200."""
    try:
        with engine.connect() as conn:
            revision = current_revision(conn)
    except Exception as exc:
        log.warning("readiness check failed: %s", exc.__class__.__name__)
        return JSONResponse({"status": "unavailable", "database": "down"}, status_code=503)
    if revision != expected_revision():
        return JSONResponse(
            {"status": "unavailable", "database": "up", "schema": revision, "expected": expected_revision()},
            status_code=503,
        )
    return {"status": "ok", "database": "up", "schema": revision}
