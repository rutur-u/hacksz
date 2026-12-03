"""Application entry point: templates, static files and page routes.

Run locally with::

    uvicorn app.main:app --reload
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from starlette.exceptions import HTTPException as StarletteHTTPException
from xml.sax.saxutils import escape as xml_escape

from app import content, i18n
from app.api import api_router
from app.config import GOATCOUNTER_CODE, SITE_URL
from app.db import SessionLocal, get_db
from app.models import ClassMeeting, ClassMembership, ClassStatus, ExtraClass
from app.services import get_goatcounter_code

BASE_DIR = Path(__file__).resolve().parent

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals.update(
    site_name=content.SITE_NAME,
    nav=content.NAV,
    current_year=datetime.now(timezone.utc).year,
    goatcounter_code=GOATCOUNTER_CODE,
)

def _load_analytics_code(request: Request, db: Session = Depends(get_db)) -> None:
    """Resolve the GoatCounter code once per page; API calls skip the query."""
    if request.url.path.startswith(("/api", "/static", "/healthz")):
        return
    request.state.goatcounter_code = get_goatcounter_code(db, GOATCOUNTER_CODE)


app = FastAPI(
    title=content.SITE_NAME,
    version="0.1.0",
    dependencies=[Depends(_load_analytics_code)],
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(api_router)


# ---------------------------------------------------------------------------
# Rate limiter (in-memory, counts failed logins only)
# ---------------------------------------------------------------------------
# Successful logins never count: a whole classroom can sit behind one campus IP.
_RATE_LIMIT_WINDOW_SECONDS = 60
_RATE_LIMIT_MAX_FAILURES = 15
_rate_buckets: dict[str, list[float]] = defaultdict(list)
_rate_lock = asyncio.Lock()


def _client_ip(request: Request) -> str:
    """Render forwards client IP in X-Forwarded-For; localhost in dev."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip", "")
    if real_ip:
        return real_ip.strip()
    if request.client is not None:
        return request.client.host or "unknown"
    return "unknown"


def _prune_bucket(timestamps: list[float], now: float) -> None:
    cutoff = now - _RATE_LIMIT_WINDOW_SECONDS
    while timestamps and timestamps[0] < cutoff:
        timestamps.pop(0)


async def _is_login_blocked(bucket: str) -> bool:
    now = time.monotonic()
    async with _rate_lock:
        timestamps = _rate_buckets[bucket]
        _prune_bucket(timestamps, now)
        return len(timestamps) >= _RATE_LIMIT_MAX_FAILURES


async def _record_login_failure(bucket: str) -> None:
    now = time.monotonic()
    async with _rate_lock:
        timestamps = _rate_buckets[bucket]
        _prune_bucket(timestamps, now)
        timestamps.append(now)


# ---------------------------------------------------------------------------
# Middlewares
# ---------------------------------------------------------------------------

# Routes that do not need security headers weakened for static file serving.
_STATIC_PATH = re.compile(r"^/static/")
# CSP sources (tight; GoatCounter needs gc.zgo.at + the counter domain).
_CSP_DEFAULT = (
    "default-src 'self'; "
    "script-src 'self' gc.zgo.at 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https: http:; "
    "font-src 'self'; "
    "frame-src https://*.goatcounter.com; "
    "connect-src 'self' https://gc.zgo.at https://*.goatcounter.com"
)


@app.middleware("http")
async def add_security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)
    path = request.url.path
    if _STATIC_PATH.match(path):
        # Static files are served via FastAPI's StaticFiles and already have
        # correct content types; CSP is still useful but skip frame guards so
        # the favicon can be loaded everywhere.
        response.headers.setdefault("Content-Security-Policy", _CSP_DEFAULT)
    else:
        response.headers.setdefault("Content-Security-Policy", _CSP_DEFAULT)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


@app.middleware("http")
async def localize(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Select the page language and persist an explicit switch in a cookie."""
    requested = request.query_params.get("lang")
    request.state.locale = i18n.resolve_locale(
        requested=requested,
        stored=request.cookies.get(i18n.LANGUAGE_COOKIE),
        accept_language=request.headers.get("accept-language"),
    )
    response = await call_next(request)
    if i18n.is_supported(requested):
        response.set_cookie(
            i18n.LANGUAGE_COOKIE,
            request.state.locale,
            max_age=i18n.LANGUAGE_COOKIE_MAX_AGE,
            httponly=True,
            samesite="lax",
        )
    return response


@app.middleware("http")
async def rate_limit_login(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    if request.method == "POST" and request.url.path == "/api/auth/login":
        bucket = f"login:{_client_ip(request)}"
        if await _is_login_blocked(bucket):
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many failed login attempts. Try again in a minute."},
                headers={"Retry-After": "60"},
            )
        response = await call_next(request)
        if response.status_code >= 400:
            await _record_login_failure(bucket)
        return response
    return await call_next(request)


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    # The request did not pass through the localize middleware path when it
    # hit a 404 from starlette directly, so we best-effort read the cookie.
    locale = getattr(request.state, "locale", None) or i18n.DEFAULT_LOCALE

    if exc.status_code == 404:
        return templates.TemplateResponse(
            request=request,
            name="error.html",
            status_code=404,
            context={
                "active": "",
                "locale": locale,
                "languages": i18n.LANGUAGES,
                "site_name": content.SITE_NAME,
                "t": lambda key, **values: i18n.translate(locale, key, **values),
                "error_code": 404,
                "error_title": i18n.translate(locale, "error.not_found.title"),
                "error_message": i18n.translate(locale, "error.not_found.message"),
            },
        )
    if exc.status_code == 405:
        return JSONResponse(status_code=405, content={"detail": exc.detail})
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    locale = getattr(request.state, "locale", None) or i18n.DEFAULT_LOCALE
    return templates.TemplateResponse(
        request=request,
        name="error.html",
        status_code=500,
        context={
            "active": "",
            "locale": locale,
            "languages": i18n.LANGUAGES,
            "site_name": content.SITE_NAME,
            "t": lambda key, **values: i18n.translate(locale, key, **values),
            "error_code": 500,
            "error_title": i18n.translate(locale, "error.server.title"),
            "error_message": i18n.translate(locale, "error.server.message"),
        },
    )


# ---------------------------------------------------------------------------
# Page rendering helper
# ---------------------------------------------------------------------------

def render(request: Request, template_name: str, active: str, **context: object) -> HTMLResponse:
    """Render a template with the navigation state every page needs."""
    locale = request.state.locale
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context={
            "active": active,
            "locale": locale,
            "languages": i18n.LANGUAGES,
            "site_name": i18n.translate(locale, "site.name"),
            "goatcounter_code": getattr(
                request.state, "goatcounter_code", GOATCOUNTER_CODE
            ),
            "i18n_json": json.dumps(
                i18n.frontend_dictionary(locale), ensure_ascii=False
            ),
            "t": lambda key, **values: i18n.translate(locale, key, **values),
            **context,
        },
    )


# ---------------------------------------------------------------------------
# Probes and routes
# ---------------------------------------------------------------------------

@app.get("/healthz", include_in_schema=False)
def healthz() -> dict[str, str]:
    """Liveness probe for Render and the scheduled keep-alive ping."""
    return {"status": "ok"}


@app.get("/robots.txt", include_in_schema=False)
def robots_txt() -> PlainTextResponse:
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /api/\n"
        "Disallow: /admin\n"
        "Disallow: /my-classes\n"
        "Disallow: /register\n"
        f"\nSitemap: {SITE_URL}/sitemap.xml\n"
    )
    return PlainTextResponse(body)


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap_xml() -> Response:
    urls = [
        f"{SITE_URL}/",
        f"{SITE_URL}/classes",
    ]
    with SessionLocal() as db:
        published = db.scalars(
            select(ExtraClass).where(ExtraClass.status == ClassStatus.PUBLISHED)
        ).all()
        for course in published:
            urls.append(f"{SITE_URL}/classes/{course.id}")

    url_entries = "\n".join(
        f"  <url><loc>{xml_escape(url)}</loc></url>" for url in urls
    )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{url_entries}\n"
        "</urlset>\n"
    )
    return Response(content=body, media_type="application/xml")


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    """Landing page built from the live catalogue, never from mock content."""
    published = ExtraClass.status == ClassStatus.PUBLISHED
    with SessionLocal() as db:
        clubs = db.scalars(
            select(ExtraClass)
            .where(published)
            .options(selectinload(ExtraClass.meetings))
            .order_by(ExtraClass.created_at.desc())
            .limit(6)
        ).all()
        stats = {
            "clubs": db.scalar(
                select(func.count()).select_from(ExtraClass).where(published)
            )
            or 0,
            "members": db.scalar(
                select(func.count(func.distinct(ClassMembership.user_id)))
            )
            or 0,
            "meetings": db.scalar(
                select(func.count())
                .select_from(ClassMeeting)
                .join(ExtraClass, ExtraClass.id == ClassMeeting.class_id)
                .where(published)
            )
            or 0,
        }
    return render(
        request,
        "index.html",
        active="home",
        clubs=clubs,
        stats=stats,
        quick_links=content.QUICK_LINKS,
    )


@app.get("/register", response_class=HTMLResponse)
def register(request: Request) -> HTMLResponse:
    return render(request, "auth.html", active="register")


@app.get("/classes", response_class=HTMLResponse)
def search_classes(request: Request) -> HTMLResponse:
    return render(request, "classes.html", active="search")


@app.get("/classes/{class_id}", response_class=HTMLResponse)
def class_detail(request: Request, class_id: int) -> HTMLResponse:
    return render(request, "class_detail.html", active="search", class_id=class_id)


@app.get("/my-classes", response_class=HTMLResponse)
def my_classes(request: Request) -> HTMLResponse:
    return render(request, "my_classes.html", active="my_classes")


@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request) -> HTMLResponse:
    return render(request, "admin.html", active="admin")


def _stub(request: Request, key: str) -> HTMLResponse:
    page = content.STUB_PAGES[key]
    return render(request, "stub.html", active=page["nav"], page=page)
