from typing import Dict
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import crud
from ..database import get_session
from ..schemas import UserCreate
from ..auth import get_password_hash
from ..dependencies import require_admin
from ..models import User


templates = Jinja2Templates(directory="templates")
router = APIRouter(tags=["users"])


def _prepare_form_data(form_data) -> Dict[str, str | None]:
    cleaned: Dict[str, str | None] = {}
    for key, value in form_data.multi_items():
        if isinstance(value, str):
            cleaned[key] = value.strip() or None
        else:
            cleaned[key] = value
    return cleaned


def _prepare_form_values_for_display(form_values: Dict[str, str | None]) -> Dict[str, str]:
    return {k: (v if v is not None else "") for k, v in form_values.items()}


@router.get("/users", response_class=HTMLResponse)
def list_users(
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    users = crud.list_users(session)
    return templates.TemplateResponse(
        "users/list.html",
        {"request": request, "users": users, "page_title": "Users"},
    )


@router.get("/users/new", response_class=HTMLResponse)
def new_user_form(request: Request, admin: User = Depends(require_admin)):
    return templates.TemplateResponse(
        "users/form.html",
        {
            "request": request,
            "page_title": "Add User",
            "action": "/users/new",
            "form_values": {},
            "errors": {},
        },
    )


@router.post("/users/new", response_class=HTMLResponse)
async def create_user(
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)
    try:
        payload = UserCreate(**cleaned)
    except ValidationError as exc:
        errors = {}
        for error in exc.errors():
            field = error["loc"][0] if error["loc"] else "unknown"
            msg = error["msg"]
            if "ensure this value has at least" in msg.lower():
                errors[field] = f"This field is required and must be at least {error.get('ctx', {}).get('limit_value', '')} characters"
            elif "ensure this value has at most" in msg.lower():
                errors[field] = f"This field must be at most {error.get('ctx', {}).get('limit_value', '')} characters"
            else:
                errors[field] = msg
        return templates.TemplateResponse(
            "users/form.html",
            {
                "request": request,
                "page_title": "Add User",
                "action": "/users/new",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    password_hash = get_password_hash(payload.password)
    user = crud.create_user(session, payload, password_hash)
    return RedirectResponse(
        url=f"/users/{user.id}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/users/{user_id}", response_class=HTMLResponse)
def user_detail(
    user_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    user = crud.get_user(session, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return templates.TemplateResponse(
        "users/detail.html",
        {"request": request, "user": user, "page_title": user.username},
    )


@router.get("/users/{user_id}/edit", response_class=HTMLResponse)
def edit_user_form(
    user_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    user = crud.get_user(session, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return templates.TemplateResponse(
        "users/form.html",
        {
            "request": request,
            "page_title": f"Edit {user.username}",
            "action": f"/users/{user.id}/edit",
            "form_values": {
                "username": user.username,
            },
            "errors": {},
        },
    )


@router.post("/users/{user_id}/edit", response_class=HTMLResponse)
async def update_user(
    user_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    user = crud.get_user(session, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)

    try:
        payload = UserCreate(**cleaned)
    except ValidationError as exc:
        errors = {}
        for error in exc.errors():
            field = error["loc"][0] if error["loc"] else "unknown"
            msg = error["msg"]
            if "ensure this value has at least" in msg.lower():
                errors[field] = f"This field is required and must be at least {error.get('ctx', {}).get('limit_value', '')} characters"
            elif "ensure this value has at most" in msg.lower():
                errors[field] = f"This field must be at most {error.get('ctx', {}).get('limit_value', '')} characters"
            else:
                errors[field] = msg
        return templates.TemplateResponse(
            "users/form.html",
            {
                "request": request,
                "page_title": f"Edit {user.username}",
                "action": f"/users/{user.id}/edit",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    password_hash = get_password_hash(payload.password)
    crud.update_user(session, user, payload, password_hash)
    return RedirectResponse(
        url=f"/users/{user.id}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/users/{user_id}/delete", response_class=HTMLResponse)
def delete_user(
    user_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin)
):
    user = crud.get_user(session, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    crud.delete_user(session, user)
    return RedirectResponse(url="/users", status_code=status.HTTP_303_SEE_OTHER)
