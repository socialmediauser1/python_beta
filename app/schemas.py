from typing import Annotated

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, StringConstraints, field_validator

from .models import ClothingCategory, UserRole

BCRYPT_MAX_BYTES = 72
MAX_DB_INT = 2**31 - 1


def _normalize_username(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value


def _check_password_bytes(value: str) -> str:
    if len(value.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError(f"Password must be at most {BCRYPT_MAX_BYTES} bytes (about 72 Latin or 36 Cyrillic letters)")
    return value


Username = Annotated[
    str,
    BeforeValidator(_normalize_username),
    StringConstraints(min_length=3, max_length=100, pattern=r"^[a-z0-9_.-]+$"),
]
# Passwords are taken exactly as typed: no stripping, no case folding.
Password = Annotated[str, StringConstraints(min_length=6), AfterValidator(_check_password_bytes)]
DbId = Annotated[int, Field(ge=1, le=MAX_DB_INT)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class ClothingCreate(BaseModel):
    name: Name
    category: ClothingCategory
    color: Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)] | None = None
    size: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] | None = None
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None = None
    image_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, v: str | None) -> str | None:
        if not v:
            return None
        if not v.lower().startswith(("http://", "https://")):
            raise ValueError("Image URL must start with http:// or https://")
        return v


class OutfitCreate(BaseModel):
    name: Name
    occasion: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None = None
    user_id: DbId
    clothing_ids: list[DbId] = Field(default_factory=list, max_length=100)

    @field_validator("clothing_ids")
    @classmethod
    def dedupe_clothing_ids(cls, v: list[int]) -> list[int]:
        return list(dict.fromkeys(v))


class UserCreate(BaseModel):
    username: Username
    password: Password
    role: UserRole = UserRole.DESIGNER


class UserUpdate(BaseModel):
    username: Username
    password: Password | None = None  # empty = keep the current password
    role: UserRole


class UserLogin(BaseModel):
    username: Annotated[str, BeforeValidator(_normalize_username), StringConstraints(min_length=1, max_length=100)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
