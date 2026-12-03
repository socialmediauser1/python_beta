from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from .. import crud
from ..auth import get_password_hash, log_in
from ..database import IS_POSTGRES, get_session
from ..dependencies import IdPath, require_admin
from ..forms import checked_form, clean_form, error_messages, values_for_display
from ..models import User, UserRole
from ..schemas import UserCreate, UserUpdate
from ..templating import templates

router = APIRouter(tags=["users"])

ROLE_OPTIONS = [(role.value, role.name.capitalize()) for role in UserRole]
USERNAME_TAKEN = "This username is already taken."
LAST_ADMIN = "There must always be at least one administrator."
ADMIN_LOCK_KEY = 0x0C057002  # any constant; shared by every replica


def _get_or_404(session: Session, user_id: int) -> User:
    user = crud.get_user_with_outfits(session, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return user


def _form(request: Request, title: str, action: str, editing: bool, form_values: dict, errors: dict, status_code=200):
    return templates.TemplateResponse(
        request,
        "users/form.html",
        {
            "page_title": title,
            "action": action,
            "editing": editing,
            "role_options": ROLE_OPTIONS,
            "form_values": form_values,
            "errors": errors,
        },
        status_code=status_code,
    )


def _is_last_admin(session: Session, user: User) -> bool:
    if not user.is_admin:
        return False
    if IS_POSTGRES:
        # Held until this request commits, so two admins demoting each other at once
        # on different replicas cannot both pass the check.
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": ADMIN_LOCK_KEY})
    return crud.count_admins(session) <= 1


@router.get("/users", response_class=HTMLResponse)
def list_users(request: Request, session: Session = Depends(get_session), admin: User = Depends(require_admin)):
    return templates.TemplateResponse(
        request, "users/list.html", {"users": crud.list_users(session), "page_title": "Users"}
    )


@router.get("/users/new", response_class=HTMLResponse)
def new_user_form(request: Request, admin: User = Depends(require_admin)):
    return _form(request, "Add User", "/users/new", False, {"role": UserRole.DESIGNER.value}, {})


@router.post("/users/new", response_class=HTMLResponse)
def create_user(
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    cleaned = clean_form(form)
    try:
        payload = UserCreate(**cleaned)
    except ValidationError as exc:
        return _form(
            request,
            "Add User",
            "/users/new",
            False,
            values_for_display(cleaned),
            error_messages(exc),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        user = crud.create_user(session, payload, get_password_hash(payload.password))
    except IntegrityError:
        return _form(
            request,
            "Add User",
            "/users/new",
            False,
            values_for_display(cleaned),
            {"username": USERNAME_TAKEN},
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return RedirectResponse(url=f"/users/{user.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/users/{user_id}", response_class=HTMLResponse)
def user_detail(
    user_id: IdPath, request: Request, session: Session = Depends(get_session), admin: User = Depends(require_admin)
):
    user = _get_or_404(session, user_id)
    return templates.TemplateResponse(request, "users/detail.html", {"user": user, "page_title": user.username})


@router.get("/users/{user_id}/edit", response_class=HTMLResponse)
def edit_user_form(
    user_id: IdPath, request: Request, session: Session = Depends(get_session), admin: User = Depends(require_admin)
):
    user = _get_or_404(session, user_id)
    values = {"username": user.username, "role": user.role.value}
    return _form(request, f"Edit {user.username}", f"/users/{user.id}/edit", True, values, {})


@router.post("/users/{user_id}/edit", response_class=HTMLResponse)
def update_user(
    user_id: IdPath,
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    user = _get_or_404(session, user_id)
    title, action = f"Edit {user.username}", f"/users/{user.id}/edit"
    cleaned = clean_form(form)

    def fail(errors: dict):
        return _form(
            request, title, action, True, values_for_display(cleaned), errors, status.HTTP_422_UNPROCESSABLE_CONTENT
        )

    try:
        payload = UserUpdate(**cleaned)
    except ValidationError as exc:
        return fail(error_messages(exc))
    if payload.role != UserRole.ADMIN and _is_last_admin(session, user):
        return fail({"role": LAST_ADMIN})

    password_hash = get_password_hash(payload.password) if payload.password else None
    try:
        crud.update_user(session, user, payload, password_hash)
    except IntegrityError:
        return fail({"username": USERNAME_TAKEN})

    if user.id == admin.id and password_hash is not None:
        log_in(request, user)  # keep the admin signed in after changing their own password
    return RedirectResponse(url=f"/users/{user.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/users/{user_id}/delete", response_class=HTMLResponse)
def delete_user(
    user_id: IdPath,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    user = _get_or_404(session, user_id)
    if _is_last_admin(session, user):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=LAST_ADMIN)
    crud.delete_user(session, user)
    return RedirectResponse(url="/users", status_code=status.HTTP_303_SEE_OTHER)
