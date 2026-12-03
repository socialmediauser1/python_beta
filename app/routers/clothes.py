from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from .. import crud
from ..database import get_session
from ..dependencies import IdPath, require_admin
from ..forms import checked_form, clean_form, error_messages, values_for_display
from ..models import ClothingCategory, User
from ..schemas import ClothingCreate
from ..templating import templates

router = APIRouter(tags=["clothes"])

CATEGORY_OPTIONS = [(choice.value, choice.name.capitalize()) for choice in ClothingCategory]


def _get_or_404(session: Session, clothing_id: int):
    item = crud.get_clothing(session, clothing_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return item


def _form(request: Request, title: str, action: str, form_values: dict, errors: dict, status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "clothes/form.html",
        {
            "page_title": title,
            "action": action,
            "category_options": CATEGORY_OPTIONS,
            "form_values": form_values,
            "errors": errors,
        },
        status_code=status_code,
    )


@router.get("/clothes", response_class=HTMLResponse)
def list_clothes(request: Request, session: Session = Depends(get_session)):
    return templates.TemplateResponse(
        request, "clothes/list.html", {"clothes": crud.list_clothes(session), "page_title": "Catalog"}
    )


@router.get("/clothes/new", response_class=HTMLResponse)
def new_clothing_form(request: Request, admin: User = Depends(require_admin)):
    return _form(request, "Add Item", "/clothes/new", {}, {})


@router.post("/clothes/new", response_class=HTMLResponse)
def create_clothing(
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    cleaned = clean_form(form)
    try:
        payload = ClothingCreate(**cleaned)
    except ValidationError as exc:
        return _form(
            request,
            "Add Item",
            "/clothes/new",
            values_for_display(cleaned),
            error_messages(exc),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    item = crud.create_clothing(session, payload)
    return RedirectResponse(url=f"/clothes/{item.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/clothes/{clothing_id}", response_class=HTMLResponse)
def clothing_detail(clothing_id: IdPath, request: Request, session: Session = Depends(get_session)):
    item = _get_or_404(session, clothing_id)
    return templates.TemplateResponse(request, "clothes/detail.html", {"item": item, "page_title": item.name})


@router.get("/clothes/{clothing_id}/edit", response_class=HTMLResponse)
def edit_clothing_form(
    clothing_id: IdPath,
    request: Request,
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    item = _get_or_404(session, clothing_id)
    values = {
        "name": item.name,
        "category": item.category.value,
        "color": item.color or "",
        "size": item.size or "",
        "description": item.description or "",
        "image_url": item.image_url or "",
    }
    return _form(request, f"Edit {item.name}", f"/clothes/{item.id}/edit", values, {})


@router.post("/clothes/{clothing_id}/edit", response_class=HTMLResponse)
def update_clothing(
    clothing_id: IdPath,
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    item = _get_or_404(session, clothing_id)
    cleaned = clean_form(form)
    try:
        payload = ClothingCreate(**cleaned)
    except ValidationError as exc:
        return _form(
            request,
            f"Edit {item.name}",
            f"/clothes/{item.id}/edit",
            values_for_display(cleaned),
            error_messages(exc),
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    crud.update_clothing(session, item, payload)
    return RedirectResponse(url=f"/clothes/{item.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/clothes/{clothing_id}/delete", response_class=HTMLResponse)
def delete_clothing(
    clothing_id: IdPath,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    admin: User = Depends(require_admin),
):
    crud.delete_clothing(session, _get_or_404(session, clothing_id))
    return RedirectResponse(url="/clothes", status_code=status.HTTP_303_SEE_OTHER)
