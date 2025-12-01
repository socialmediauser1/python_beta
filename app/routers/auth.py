from typing import Dict
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.orm import Session

from .. import crud
from ..database import get_session
from ..schemas import UserCreate, UserLogin
from ..auth import get_password_hash, authenticate_user

templates = Jinja2Templates(directory="templates")
router = APIRouter(tags=["auth"])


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


@router.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse(
        "auth/login.html",
        {
            "request": request,
            "page_title": "Login",
            "form_values": {},
            "errors": {},
        },
    )


@router.post("/login", response_class=HTMLResponse)
async def login(request: Request, session: Session = Depends(get_session)):
    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)
    
    try:
        payload = UserLogin(**cleaned)
    except ValidationError as exc:
        errors = {}
        for error in exc.errors():
            field = error["loc"][0] if error["loc"] else "unknown"
            errors[field] = error["msg"]
        return templates.TemplateResponse(
            "auth/login.html",
            {
                "request": request,
                "page_title": "Login",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    
    user = authenticate_user(session, payload.username, payload.password)
    if not user:
        return templates.TemplateResponse(
            "auth/login.html",
            {
                "request": request,
                "page_title": "Login",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": {"general": "Invalid username or password"},
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    
    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    response.set_cookie(key="user_id", value=str(user.id), httponly=True, samesite="lax")
    return response


@router.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request):
    return templates.TemplateResponse(
        "auth/signup.html",
        {
            "request": request,
            "page_title": "Sign Up",
            "form_values": {},
            "errors": {},
        },
    )


@router.post("/signup", response_class=HTMLResponse)
async def signup(request: Request, session: Session = Depends(get_session)):
    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)
    
    existing_user = crud.get_user_by_username(session, cleaned.get("username", ""))
    if existing_user:
        return templates.TemplateResponse(
            "auth/signup.html",
            {
                "request": request,
                "page_title": "Sign Up",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": {"username": "This username is already taken"},
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    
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
            "auth/signup.html",
            {
                "request": request,
                "page_title": "Sign Up",
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    
    password_hash = get_password_hash(payload.password)
    user = crud.create_user(session, payload, password_hash)
    
    response = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    response.set_cookie(key="user_id", value=str(user.id), httponly=True, samesite="lax")
    return response


@router.post("/logout", response_class=HTMLResponse)
def logout():
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(key="user_id")
    return response
