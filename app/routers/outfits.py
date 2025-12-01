from typing import Dict, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import select

from .. import crud, models
from ..database import get_session
from ..schemas import OutfitCreate
from ..dependencies import get_current_user_obj


templates = Jinja2Templates(directory="templates")
router = APIRouter(tags=["outfits"])


def _prepare_form_data(form_data) -> Dict[str, str | None | List[int]]:
    cleaned: Dict[str, str | None | List[int]] = {}
    clothing_ids = []
    
    for key, value in form_data.multi_items():
        if key == "clothing_ids":
            try:
                clothing_ids.append(int(value))
            except (ValueError, TypeError):
                pass
        elif isinstance(value, str):
            cleaned[key] = value.strip() or None
        else:
            cleaned[key] = value
    
    if clothing_ids:
        cleaned["clothing_ids"] = clothing_ids
    else:
        cleaned["clothing_ids"] = []
    
    return cleaned


def _prepare_form_values_for_display(form_values: Dict) -> Dict[str, str | List[int]]:
    result = {}
    for k, v in form_values.items():
        if k == "clothing_ids":
            result[k] = v if isinstance(v, list) else []
        else:
            result[k] = (v if v is not None else "")
    return result


@router.get("/outfits", response_class=HTMLResponse)
def list_outfits(
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    if user.role.value == "admin":
        outfits = crud.list_outfits(session)
    else:
        stmt = (
            select(models.Outfit)
            .options(joinedload(models.Outfit.user), joinedload(models.Outfit.items).joinedload(models.OutfitItem.clothing))
            .where(models.Outfit.user_id == user.id)
            .order_by(models.Outfit.created_at.desc())
        )
        outfits = list(session.scalars(stmt).unique())
    
    return templates.TemplateResponse(
        "outfits/list.html",
        {"request": request, "outfits": outfits, "page_title": "Outfits"},
    )


@router.get("/outfits/new", response_class=HTMLResponse)
def new_outfit_form(
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    clothes = crud.list_clothes(session)
    return templates.TemplateResponse(
        "outfits/form.html",
        {
            "request": request,
            "page_title": "Create Outfit",
            "action": "/outfits/new",
            "clothes": clothes,
            "form_values": {"clothing_ids": []},
            "errors": {},
        },
    )


@router.post("/outfits/new", response_class=HTMLResponse)
async def create_outfit(
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)
    
    cleaned["user_id"] = user.id
    
    try:
        payload = OutfitCreate(**cleaned)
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
        
        clothes = crud.list_clothes(session)
        return templates.TemplateResponse(
            "outfits/form.html",
            {
                "request": request,
                "page_title": "Create Outfit",
                "action": "/outfits/new",
                "clothes": clothes,
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    outfit = crud.create_outfit(session, payload)
    return RedirectResponse(
        url=f"/outfits/{outfit.id}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.get("/outfits/{outfit_id}", response_class=HTMLResponse)
def outfit_detail(
    outfit_id: int, request: Request, session: Session = Depends(get_session)
):
    outfit = crud.get_outfit(session, outfit_id)
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return templates.TemplateResponse(
        "outfits/detail.html",
        {"request": request, "outfit": outfit, "page_title": outfit.name},
    )


@router.get("/outfits/{outfit_id}/edit", response_class=HTMLResponse)
def edit_outfit_form(
    outfit_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    outfit = crud.get_outfit(session, outfit_id)
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    
    is_admin = user.role.value == "admin"
    if not is_admin and outfit.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    
    clothes = crud.list_clothes(session)
    clothing_ids = [item.clothing_id for item in outfit.items]
    
    users = None
    if is_admin:
        users = crud.list_users(session)
    
    return templates.TemplateResponse(
        "outfits/form.html",
        {
            "request": request,
            "page_title": f"Edit {outfit.name}",
            "action": f"/outfits/{outfit.id}/edit",
            "clothes": clothes,
            "users": users,
            "is_admin": is_admin,
            "form_values": {
                "name": outfit.name,
                "occasion": outfit.occasion or "",
                "notes": outfit.notes or "",
                "user_id": str(outfit.user_id),
                "clothing_ids": clothing_ids,
            },
            "errors": {},
        },
    )


@router.post("/outfits/{outfit_id}/edit", response_class=HTMLResponse)
async def update_outfit(
    outfit_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    outfit = crud.get_outfit(session, outfit_id)
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    
    is_admin = user.role.value == "admin"
    if not is_admin and outfit.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    form_raw = await request.form()
    cleaned = _prepare_form_data(form_raw)
    
    if not is_admin:
        cleaned["user_id"] = user.id
    elif "user_id" in cleaned and cleaned["user_id"]:
        try:
            cleaned["user_id"] = int(cleaned["user_id"])
        except (ValueError, TypeError):
            cleaned["user_id"] = user.id
    else:
        cleaned["user_id"] = user.id

    try:
        payload = OutfitCreate(**cleaned)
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
        
        clothes = crud.list_clothes(session)
        users = None
        if is_admin:
            users = crud.list_users(session)
        return templates.TemplateResponse(
            "outfits/form.html",
            {
                "request": request,
                "page_title": f"Edit {outfit.name}",
                "action": f"/outfits/{outfit.id}/edit",
                "clothes": clothes,
                "users": users,
                "is_admin": is_admin,
                "form_values": _prepare_form_values_for_display(cleaned),
                "errors": errors,
            },
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    crud.update_outfit(session, outfit, payload)
    return RedirectResponse(
        url=f"/outfits/{outfit.id}", status_code=status.HTTP_303_SEE_OTHER
    )


@router.post("/outfits/{outfit_id}/delete", response_class=HTMLResponse)
def delete_outfit(
    outfit_id: int, 
    request: Request, 
    session: Session = Depends(get_session),
    user: models.User = Depends(get_current_user_obj)
):
    outfit = crud.get_outfit(session, outfit_id)
    if not outfit:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    
    is_admin = user.role.value == "admin"
    if not is_admin and outfit.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    
    crud.delete_outfit(session, outfit)
    return RedirectResponse(url="/outfits", status_code=status.HTTP_303_SEE_OTHER)
