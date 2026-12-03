from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.datastructures import FormData

from .. import crud, models
from ..database import get_session
from ..dependencies import (
    IdPath,
    can_manage_outfit,
    ensure_can_manage_outfit,
    get_current_user_obj,
    require_designer,
)
from ..forms import checked_form, clean_form, error_messages, int_list, values_for_display
from ..schemas import OutfitCreate
from ..templating import templates

router = APIRouter(tags=["outfits"])


def _get_or_404(session: Session, outfit_id: int) -> models.Outfit:
    outfit = crud.get_outfit(session, outfit_id)
    if outfit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return outfit


def _form(
    request: Request,
    session: Session,
    user: models.User,
    title: str,
    action: str,
    form_values: dict,
    errors: dict,
    status_code: int = 200,
):
    return templates.TemplateResponse(
        request,
        "outfits/form.html",
        {
            "page_title": title,
            "action": action,
            "clothes": crud.list_clothes(session),
            # Only admins choose the designer, and only when editing.
            "users": crud.list_users(session) if user.is_admin and action != "/outfits/new" else None,
            "form_values": form_values,
            "errors": errors,
        },
        status_code=status_code,
    )


def _parse(cleaned: dict, user: models.User, session: Session):
    """Validate the submitted outfit (cleaned["user_id"] is already decided). Returns (payload, errors)."""
    cleaned["clothing_ids"] = int_list(cleaned.get("clothing_ids", []))
    try:
        payload = OutfitCreate(**cleaned)
    except ValidationError as exc:
        return None, error_messages(exc)
    if user.is_admin and crud.get_user(session, payload.user_id) is None:
        return None, {"user_id": "That designer does not exist."}
    return payload, {}


@router.get("/outfits", response_class=HTMLResponse)
def list_outfits(
    request: Request, session: Session = Depends(get_session), user: models.User = Depends(get_current_user_obj)
):
    outfits = crud.list_outfits(session, owner_id=None if user.is_admin else user.id)
    return templates.TemplateResponse(request, "outfits/list.html", {"outfits": outfits, "page_title": "Outfits"})


@router.get("/outfits/new", response_class=HTMLResponse)
def new_outfit_form(
    request: Request, session: Session = Depends(get_session), user: models.User = Depends(require_designer)
):
    return _form(request, session, user, "Create Outfit", "/outfits/new", {"clothing_ids": []}, {})


@router.post("/outfits/new", response_class=HTMLResponse)
def create_outfit(
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    user: models.User = Depends(require_designer),
):
    cleaned = clean_form(form, list_fields=("clothing_ids",))
    cleaned["user_id"] = user.id  # new outfits always belong to the person creating them
    payload, errors = _parse(cleaned, user, session)
    if errors:
        return _form(
            request,
            session,
            user,
            "Create Outfit",
            "/outfits/new",
            values_for_display(cleaned),
            errors,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    outfit = crud.create_outfit(session, payload)
    return RedirectResponse(url=f"/outfits/{outfit.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.get("/outfits/{outfit_id}", response_class=HTMLResponse)
def outfit_detail(
    outfit_id: IdPath,
    request: Request,
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj),
):
    outfit = _get_or_404(session, outfit_id)
    ensure_can_manage_outfit(user, outfit)
    return templates.TemplateResponse(
        request,
        "outfits/detail.html",
        {"outfit": outfit, "page_title": outfit.name, "can_manage": can_manage_outfit(user, outfit)},
    )


@router.get("/outfits/{outfit_id}/edit", response_class=HTMLResponse)
def edit_outfit_form(
    outfit_id: IdPath,
    request: Request,
    session: Session = Depends(get_session),
    user: models.User = Depends(require_designer),
):
    outfit = _get_or_404(session, outfit_id)
    ensure_can_manage_outfit(user, outfit)
    values = {
        "name": outfit.name,
        "occasion": outfit.occasion or "",
        "notes": outfit.notes or "",
        "user_id": outfit.user_id,
        "clothing_ids": [item.clothing_id for item in outfit.items],
    }
    return _form(request, session, user, f"Edit {outfit.name}", f"/outfits/{outfit.id}/edit", values, {})


@router.post("/outfits/{outfit_id}/edit", response_class=HTMLResponse)
def update_outfit(
    outfit_id: IdPath,
    request: Request,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    user: models.User = Depends(require_designer),
):
    outfit = _get_or_404(session, outfit_id)
    ensure_can_manage_outfit(user, outfit)
    cleaned = clean_form(form, list_fields=("clothing_ids",))
    if user.is_admin:
        cleaned["user_id"] = int_list([cleaned["user_id"]])[0] if cleaned.get("user_id") else outfit.user_id
    else:
        cleaned["user_id"] = user.id  # designers cannot give their outfits away
    payload, errors = _parse(cleaned, user, session)
    if errors:
        return _form(
            request,
            session,
            user,
            f"Edit {outfit.name}",
            f"/outfits/{outfit.id}/edit",
            values_for_display(cleaned),
            errors,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    crud.update_outfit(session, outfit, payload)
    return RedirectResponse(url=f"/outfits/{outfit.id}", status_code=status.HTTP_303_SEE_OTHER)


@router.post("/outfits/{outfit_id}/delete", response_class=HTMLResponse)
def delete_outfit(
    outfit_id: IdPath,
    form: FormData = Depends(checked_form),
    session: Session = Depends(get_session),
    user: models.User = Depends(require_designer),
):
    outfit = _get_or_404(session, outfit_id)
    ensure_can_manage_outfit(user, outfit)
    crud.delete_outfit(session, outfit)
    return RedirectResponse(url="/outfits", status_code=status.HTTP_303_SEE_OTHER)
