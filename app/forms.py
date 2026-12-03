"""Form parsing, CSRF protection and friendly validation messages, shared by all routers."""

import hmac
import logging
import secrets
from typing import Any, Dict, List

from fastapi import HTTPException, Request, status
from pydantic import ValidationError
from starlette.datastructures import FormData

from .config import settings

log = logging.getLogger("costume.forms")

CSRF_FIELD = "csrf_token"
# Fields whose value is used exactly as typed.
RAW_FIELDS = {"password", CSRF_FIELD}


def csrf_token(request: Request) -> str:
    token = request.session.get("csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf"] = token
    return token


async def checked_form(request: Request) -> FormData:
    """Dependency for every POST route: reads the form and rejects it without a valid CSRF token.

    It is async so the route itself can be a plain `def` that FastAPI runs in a thread pool,
    keeping bcrypt and database calls off the event loop.
    """
    form = await request.form()
    expected = request.session.get("csrf")
    sent = form.get(CSRF_FIELD)
    if not expected or not isinstance(sent, str) or not hmac.compare_digest(sent, expected):
        if settings.cookie_secure and request.url.scheme != "https":
            log.warning(
                "form rejected: COOKIE_SECURE is on but this request arrived over %s, so the browser "
                "never sent the session cookie; serve the site over HTTPS (and set TRUSTED_PROXIES behind "
                "a load balancer) or set COOKIE_SECURE=false",
                request.url.scheme,
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your form expired or was sent from another site. Reload the page and try again.",
        )
    # PostgreSQL text cannot hold NUL bytes; no legitimate form field contains one.
    if any(isinstance(v, str) and "\x00" in v for _, v in form.multi_items()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The form contains invalid characters.")
    return form


def clean_form(form: FormData, list_fields: tuple[str, ...] = ()) -> Dict[str, Any]:
    """Strip text fields. Blank fields are left out, so required ones report "missing"."""
    cleaned: Dict[str, Any] = {}
    for field in list_fields:
        cleaned[field] = []
    for key, value in form.multi_items():
        if key == CSRF_FIELD or not isinstance(value, str):
            continue
        if key in list_fields:
            cleaned[key].append(value)
        elif key in RAW_FIELDS:
            if value:
                cleaned[key] = value
        elif value.strip():
            cleaned[key] = value.strip()
    return cleaned


def int_list(values: List[str]) -> List[str | int]:
    """Turn submitted checkbox values into ints where possible (bad ones are left for pydantic to reject)."""
    out: List[str | int] = []
    for v in values:
        try:
            out.append(int(v))
        except ValueError:
            out.append(v)
    return out


def values_for_display(cleaned: Dict[str, Any]) -> Dict[str, Any]:
    return {k: ("" if v is None else v) for k, v in cleaned.items() if k not in RAW_FIELDS}


def error_messages(exc: ValidationError) -> Dict[str, str]:
    errors: Dict[str, str] = {}
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else "general"
        if field in errors:
            continue
        kind = error["type"]
        ctx = error.get("ctx") or {}
        # Strings with a BeforeValidator report too_short/too_long with field_type "Value".
        is_list = ctx.get("field_type") == "List"
        if kind == "missing" or (kind == "string_type" and error.get("input") is None):
            msg = "This field is required."
        elif kind == "string_too_short" or (kind == "too_short" and not is_list):
            msg = f"Must be at least {ctx.get('min_length')} characters."
        elif kind == "string_too_long" or (kind == "too_long" and not is_list):
            msg = f"Must be at most {ctx.get('max_length')} characters."
        elif kind == "enum":
            msg = "Please select one of the options."
        elif kind == "string_pattern_mismatch":
            msg = "Use only lowercase letters, digits, dot, dash and underscore."
        elif kind in {"int_parsing", "int_type", "greater_than_equal", "less_than_equal"}:
            msg = "Please select a valid option."
        elif kind == "too_long":
            msg = "Too many items selected."
        elif kind == "value_error":
            msg = str(ctx.get("error") or error["msg"]).removeprefix("Value error, ")
        else:
            msg = error["msg"]
        errors[field] = msg
    return errors
