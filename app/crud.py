from typing import List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from . import models
from .schemas import ClothingCreate, OutfitCreate, UserCreate

def list_clothes(session: Session) -> List[models.Clothing]:
    stmt = select(models.Clothing).order_by(models.Clothing.created_at.desc())
    return list(session.scalars(stmt))

def get_clothing(session: Session, clothing_id: int) -> Optional[models.Clothing]:
    return session.get(models.Clothing, clothing_id)

def create_clothing(session: Session, payload: ClothingCreate) -> models.Clothing:
    clothing = models.Clothing(**payload.model_dump())
    session.add(clothing)
    session.commit()
    session.refresh(clothing)
    return clothing

def update_clothing(
    session: Session, clothing: models.Clothing, payload: ClothingCreate
) -> models.Clothing:
    for field, value in payload.model_dump().items():
        setattr(clothing, field, value)
    session.add(clothing)
    session.commit()
    session.refresh(clothing)
    return clothing

def delete_clothing(session: Session, clothing: models.Clothing) -> None:
    session.delete(clothing)
    session.commit()

def list_users(session: Session) -> List[models.User]:
    stmt = (
        select(models.User)
        .options(joinedload(models.User.outfits))
        .order_by(models.User.created_at.desc())
    )
    return list(session.scalars(stmt).unique())

def get_user(session: Session, user_id: int) -> Optional[models.User]:
    stmt = (
        select(models.User)
        .options(joinedload(models.User.outfits))
        .where(models.User.id == user_id)
    )
    return session.scalar(stmt)

def get_user_by_username(session: Session, username: str) -> Optional[models.User]:
    stmt = (
        select(models.User)
        .where(models.User.username == username)
    )
    return session.scalar(stmt)

def create_user(session: Session, payload: UserCreate, password_hash: str) -> models.User:
    user_data = payload.model_dump(exclude={"password"})
    user_data["password_hash"] = password_hash
    user = models.User(**user_data)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user

def update_user(
    session: Session, user: models.User, payload: UserCreate, password_hash: str
) -> models.User:
    user_data = payload.model_dump(exclude={"password"})
    user_data["password_hash"] = password_hash
    for field, value in user_data.items():
        setattr(user, field, value)
    session.add(user)
    session.commit()
    session.refresh(user)
    return user

def delete_user(session: Session, user: models.User) -> None:
    session.delete(user)
    session.commit()

def list_outfits(session: Session) -> List[models.Outfit]:
    stmt = (
        select(models.Outfit)
        .options(joinedload(models.Outfit.user), joinedload(models.Outfit.items).joinedload(models.OutfitItem.clothing))
        .order_by(models.Outfit.created_at.desc())
    )
    return list(session.scalars(stmt).unique())

def get_outfit(session: Session, outfit_id: int) -> Optional[models.Outfit]:
    stmt = (
        select(models.Outfit)
        .options(joinedload(models.Outfit.user), joinedload(models.Outfit.items).joinedload(models.OutfitItem.clothing))
        .where(models.Outfit.id == outfit_id)
    )
    return session.scalar(stmt)

def create_outfit(session: Session, payload: OutfitCreate) -> models.Outfit:
    outfit_data = payload.model_dump()
    clothing_ids = outfit_data.pop('clothing_ids', [])
    
    outfit = models.Outfit(**outfit_data)
    session.add(outfit)
    session.flush()
    
    for clothing_id in clothing_ids:
        clothing = get_clothing(session, clothing_id)
        if clothing:
            outfit_item = models.OutfitItem(
                outfit_id=outfit.id,
                clothing_id=clothing_id
            )
            session.add(outfit_item)
    
    session.commit()
    session.refresh(outfit)
    return outfit

def update_outfit(
    session: Session, outfit: models.Outfit, payload: OutfitCreate
) -> models.Outfit:
    outfit_data = payload.model_dump()
    clothing_ids = outfit_data.pop('clothing_ids', [])
    
    for field, value in outfit_data.items():
        setattr(outfit, field, value)
    
    for item in outfit.items:
        session.delete(item)
    session.flush()
    
    for clothing_id in clothing_ids:
        clothing = get_clothing(session, clothing_id)
        if clothing:
            outfit_item = models.OutfitItem(
                outfit_id=outfit.id,
                clothing_id=clothing_id
            )
            session.add(outfit_item)
    
    session.add(outfit)
    session.commit()
    session.refresh(outfit)
    return outfit

def delete_outfit(session: Session, outfit: models.Outfit) -> None:
    session.delete(outfit)
    session.commit()
