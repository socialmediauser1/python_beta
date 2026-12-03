from typing import List, Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from . import models
from .schemas import ClothingCreate, OutfitCreate, UserCreate, UserUpdate


# --- clothes ---------------------------------------------------------------

def list_clothes(session: Session) -> List[models.Clothing]:
    stmt = select(models.Clothing).order_by(models.Clothing.created_at.desc(), models.Clothing.id.desc())
    return list(session.scalars(stmt))


def get_clothing(session: Session, clothing_id: int) -> Optional[models.Clothing]:
    return session.get(models.Clothing, clothing_id)


def create_clothing(session: Session, payload: ClothingCreate) -> models.Clothing:
    clothing = models.Clothing(**payload.model_dump())
    session.add(clothing)
    session.commit()
    return clothing


def update_clothing(session: Session, clothing: models.Clothing, payload: ClothingCreate) -> models.Clothing:
    for field, value in payload.model_dump().items():
        setattr(clothing, field, value)
    session.commit()
    return clothing


def delete_clothing(session: Session, clothing: models.Clothing) -> None:
    session.delete(clothing)
    session.commit()


# --- users -----------------------------------------------------------------

def list_users(session: Session) -> List[models.User]:
    stmt = (
        select(models.User)
        .options(selectinload(models.User.outfits))
        .order_by(models.User.created_at.desc(), models.User.id.desc())
    )
    return list(session.scalars(stmt))


def get_user(session: Session, user_id: int) -> Optional[models.User]:
    return session.get(models.User, user_id)


def get_user_with_outfits(session: Session, user_id: int) -> Optional[models.User]:
    stmt = select(models.User).options(selectinload(models.User.outfits)).where(models.User.id == user_id)
    return session.scalar(stmt)


def get_user_by_username(session: Session, username: str) -> Optional[models.User]:
    return session.scalar(select(models.User).where(models.User.username == username))


def count_admins(session: Session) -> int:
    return session.scalar(
        select(func.count()).select_from(models.User).where(models.User.role == models.UserRole.ADMIN)
    )


def create_user(session: Session, payload: UserCreate, password_hash: str) -> models.User:
    """Raises sqlalchemy.exc.IntegrityError if the username is taken (the session is rolled back)."""
    user = models.User(username=payload.username, password_hash=password_hash, role=payload.role)
    session.add(user)
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return user


def update_user(
    session: Session, user: models.User, payload: UserUpdate, password_hash: Optional[str]
) -> models.User:
    """Raises sqlalchemy.exc.IntegrityError if the new username is taken (the session is rolled back)."""
    user.username = payload.username
    user.role = payload.role
    if password_hash is not None:
        user.password_hash = password_hash
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return user


def delete_user(session: Session, user: models.User) -> None:
    session.delete(user)
    session.commit()


def bump_session_version(session: Session, user: models.User) -> None:
    session.execute(
        update(models.User)
        .where(models.User.id == user.id)
        .values(session_version=models.User.session_version + 1)
    )
    session.commit()


# --- outfits ---------------------------------------------------------------

def _outfit_query():
    return select(models.Outfit).options(
        selectinload(models.Outfit.user),
        selectinload(models.Outfit.items).selectinload(models.OutfitItem.clothing),
    )


def list_outfits(session: Session, owner_id: Optional[int] = None) -> List[models.Outfit]:
    stmt = _outfit_query().order_by(models.Outfit.created_at.desc(), models.Outfit.id.desc())
    if owner_id is not None:
        stmt = stmt.where(models.Outfit.user_id == owner_id)
    return list(session.scalars(stmt))


def get_outfit(session: Session, outfit_id: int) -> Optional[models.Outfit]:
    return session.scalar(_outfit_query().where(models.Outfit.id == outfit_id))


def _existing_clothing_ids(session: Session, clothing_ids: List[int]) -> List[int]:
    if not clothing_ids:
        return []
    found = set(session.scalars(select(models.Clothing.id).where(models.Clothing.id.in_(clothing_ids))))
    return [cid for cid in clothing_ids if cid in found]  # keeps the order the user chose


def create_outfit(session: Session, payload: OutfitCreate) -> models.Outfit:
    data = payload.model_dump(exclude={"clothing_ids"})
    outfit = models.Outfit(**data)
    outfit.items = [
        models.OutfitItem(clothing_id=cid) for cid in _existing_clothing_ids(session, payload.clothing_ids)
    ]
    session.add(outfit)
    session.commit()
    return outfit


def update_outfit(session: Session, outfit: models.Outfit, payload: OutfitCreate) -> models.Outfit:
    for field, value in payload.model_dump(exclude={"clothing_ids"}).items():
        setattr(outfit, field, value)
    wanted = _existing_clothing_ids(session, payload.clothing_ids)
    kept = {item.clothing_id: item for item in outfit.items if item.clothing_id in wanted}
    outfit.items = [kept.get(cid) or models.OutfitItem(clothing_id=cid) for cid in wanted]
    session.commit()
    return outfit


def delete_outfit(session: Session, outfit: models.Outfit) -> None:
    session.delete(outfit)
    session.commit()
