from fastapi import FastAPI, Request, status, Depends
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException
from dotenv import load_dotenv
from sqlalchemy.orm import Session
from .database import Base, engine, get_session
from .routers import clothes, outfits, users, auth
from . import crud
from .middleware import AdminStatusMiddleware

load_dotenv()

app = FastAPI(title="Costume Constructor")
templates = Jinja2Templates(directory="templates")

app.add_middleware(AdminStatusMiddleware)

@app.on_event("startup")
def on_startup() -> None:
    try:
        Base.metadata.create_all(bind=engine)
    except Exception as e:
        print(f"Warning: Could not create database tables: {e}")
        print("Application will continue, but database operations may fail.")

app.include_router(clothes.router)
app.include_router(outfits.router)
app.include_router(users.router)
app.include_router(auth.router)
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return templates.TemplateResponse(
            "errors/404.html",
            {"request": request, "page_title": "Not Found"},
            status_code=404
        )
    elif exc.status_code == 401:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    elif exc.status_code == 403:
        return templates.TemplateResponse(
            "errors/error.html",
            {
                "request": request,
                "page_title": "Access Denied",
                "error_code": 403,
                "error_message": "You don't have permission to access this resource. Admin access required."
            },
            status_code=403
        )
    return templates.TemplateResponse(
        "errors/error.html",
        {
            "request": request,
            "page_title": "Error",
            "error_code": exc.status_code,
            "error_message": exc.detail
        },
        status_code=exc.status_code
    )


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    return templates.TemplateResponse(
        "errors/error.html",
        {
            "request": request,
            "page_title": "Error",
            "error_code": 500,
            "error_message": "An unexpected error occurred. Please try again later."
        },
        status_code=500
    )

@app.get("/", response_class=HTMLResponse)
async def home(request: Request, session: Session = Depends(get_session)):
    user_id = request.cookies.get("user_id")
    if not user_id:
        return RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    
    return templates.TemplateResponse(
        "home.html", {"request": request, "page_title": "Home"}
    )

@app.get("/health", response_class=JSONResponse)
async def healthcheck():
    return {"status": "ok"}
