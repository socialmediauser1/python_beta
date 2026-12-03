from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, TypeDecorator, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EnumValueType(TypeDecorator):
    """Stores an Enum as its lowercase value in a VARCHAR column (no native DB enum to migrate)."""

    impl = String
    cache_ok = True

    def __init__(self, enum_class, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.enum_class = enum_class

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, self.enum_class):
            return value.value
        return self.enum_class(value).value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return self.enum_class(value)


class UserRole(str, Enum):
    GUEST = "guest"  # read-only: browses the catalog, cannot create outfits
    DESIGNER = "designer"
    ADMIN = "admin"


class ClothingCategory(str, Enum):
    TOP = "top"
    BOTTOM = "bottom"
    SHOES = "shoes"
    HATS = "hats"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(
        EnumValueType(UserRole, length=20), default=UserRole.DESIGNER, nullable=False
    )
    # Part of every session fingerprint: bumping it (log out, password change) ends all sessions.
    session_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    outfits: Mapped[List["Outfit"]] = relationship(
        "Outfit", back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.ADMIN

    @property
    def can_design(self) -> bool:
        return self.role in (UserRole.DESIGNER, UserRole.ADMIN)


class Clothing(Base):
    __tablename__ = "clothes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[ClothingCategory] = mapped_column(EnumValueType(ClothingCategory, length=20), nullable=False)
    color: Mapped[str | None] = mapped_column(String(50), nullable=True)
    size: Mapped[str | None] = mapped_column(String(40), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    outfit_items: Mapped[List["OutfitItem"]] = relationship(
        "OutfitItem", back_populates="clothing", cascade="all, delete-orphan", passive_deletes=True
    )


class Outfit(Base):
    __tablename__ = "outfits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    occasion: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped[User] = relationship("User", back_populates="outfits")
    items: Mapped[List["OutfitItem"]] = relationship(
        "OutfitItem", back_populates="outfit", cascade="all, delete-orphan", passive_deletes=True
    )


class OutfitItem(Base):
    __tablename__ = "outfit_items"
    __table_args__ = (UniqueConstraint("outfit_id", "clothing_id", name="uq_outfit_items_outfit_clothing"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    outfit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("outfits.id", ondelete="CASCADE"), nullable=False, index=True
    )
    clothing_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("clothes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    placement: Mapped[str | None] = mapped_column(String(50), nullable=True)

    outfit: Mapped[Outfit] = relationship("Outfit", back_populates="items")
    clothing: Mapped[Clothing] = relationship("Clothing", back_populates="outfit_items")


class RateLimit(Base):
    """Fixed-window request counters shared by all replicas (login and sign-up throttling)."""

    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    hits: Mapped[int] = mapped_column(Integer, nullable=False)
    window_started: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
