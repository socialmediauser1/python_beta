from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from sqlalchemy.orm import Session
from .database import SessionLocal
from . import crud


class AdminStatusMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        is_admin = False
        user_id = request.cookies.get("user_id")
        if user_id:
            session = SessionLocal()
            try:
                try:
                    user = crud.get_user(session, int(user_id))
                    is_admin = user and user.role.value == "admin"
                except (ValueError, TypeError):
                    pass
            finally:
                session.close()
        
        request.state.is_admin = is_admin
        response = await call_next(request)
        return response
