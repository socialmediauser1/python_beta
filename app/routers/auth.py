from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from .. import crud, models, ratelimit
from ..auth import authenticate_user, get_password_hash, log_in, log_out
from ..config import settings
from ..database import get_session
from ..dependencies import get_optional_user
from ..forms import checked_form, clean_form, error_messages, values_for_display
from ..models import UserRole
from ..schemas import UserCreate, UserLogin
from ..templating import templates

router = APIRouter(tags=["auth"])

USERNAME_TAKEN = "This username is already taken."
TOO_MANY = "Too many attempts from your network. Wait a few minutes and try again."


def _render(request: Request, name: str, title: str, form_values=None, errors=None, status_code: int = 200):
    return templates.TemplateResponse(
        request,
        name,
        {"page_title": title, "form_values": form_values or {}, "errors": errors or {}},
        status_code=status_code,
    )


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request, user: models.User | None = Depends(get_optional_user)):
    if user is not None:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return _render(request, "auth/login.html", "Login")


@router.post("/login", response_class=HTMLResponse)
def login(request: Request, form: FormData = Depends(checked_form), session: Session = Depends(get_session)):
    cleaned = clean_form(form)
    try:
        payload = UserLogin(**cleaned)
    except ValidationError as exc:
        return _render(
            request,
            "auth/login.html",
            "Login",
            values_for_display(cleaned),
            error_messages(exc),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    address = ratelimit.client_address(request)
    # Counted before the password is checked, so parallel guesses cannot exceed the limit.
    # Keyed by client address: nobody can lock someone else out from another network.
    allowed = ratelimit.hit(session, ratelimit.LOGIN_PER_ADDRESS, address) and ratelimit.hit(
        session, ratelimit.LOGIN_PER_ACCOUNT, address, payload.username
    )
    if not allowed:
        return _render(
            request,
            "auth/login.html",
            "Login",
            values_for_display(cleaned),
            {"general": TOO_MANY},
            status.HTTP_429_TOO_MANY_REQUESTS,
        )

    user = authenticate_user(session, payload.username, payload.password)
    if user is None:
        return _render(
            request,
            "auth/login.html",
            "Login",
            values_for_display(cleaned),
            {"general": "Invalid username or password."},
            status.HTTP_401_UNAUTHORIZED,
        )

    ratelimit.reset(session, ratelimit.LOGIN_PER_ACCOUNT, address, payload.username)
    log_in(request, user)
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request, user: models.User | None = Depends(get_optional_user)):
    if user is not None:
        return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    return _render(request, "auth/signup.html", "Sign Up")


@router.post("/signup", response_class=HTMLResponse)
def signup(request: Request, form: FormData = Depends(checked_form), session: Session = Depends(get_session)):
    cleaned = clean_form(form)
    cleaned.pop("role", None)  # self sign-up always creates a designer
    try:
        payload = UserCreate(**cleaned, role=UserRole.DESIGNER)
    except ValidationError as exc:
        return _render(
            request,
            "auth/signup.html",
            "Sign Up",
            values_for_display(cleaned),
            error_messages(exc),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    if not ratelimit.hit(session, ratelimit.SIGNUP_PER_ADDRESS, ratelimit.client_address(request)):
        return _render(
            request,
            "auth/signup.html",
            "Sign Up",
            values_for_display(cleaned),
            {"general": TOO_MANY},
            status.HTTP_429_TOO_MANY_REQUESTS,
        )
    # The configured admin name is reserved, even after that account is renamed or deleted.
    if payload.username == settings.admin_username or crud.get_user_by_username(session, payload.username):
        return _render(
            request,
            "auth/signup.html",
            "Sign Up",
            values_for_display(cleaned),
            {"username": USERNAME_TAKEN},
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        user = crud.create_user(session, payload, get_password_hash(payload.password))
    except IntegrityError:  # someone took the name between the check and the insert
        return _render(
            request,
            "auth/signup.html",
            "Sign Up",
            values_for_display(cleaned),
            {"username": USERNAME_TAKEN},
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    log_in(request, user)
    return RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/logout", response_class=HTMLResponse)
def logout(
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    user: models.User | None = Depends(get_optional_user),
):
    log_out(request, session, user)
    return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
