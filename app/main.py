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
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from xml.sax.saxutils import escape as xml_escape

from app import content, i18n, mailer, services, support
from app.api import api_router
from app.config import (
    BOOTSTRAP_ADMIN_EMAIL,
    BOOTSTRAP_ADMIN_NAME,
    BOOTSTRAP_ADMIN_PASSWORD,
    EXPOSE_API_DOCS,
    GOATCOUNTER_CODE,
    SEED_DEMO,
    SEED_DEMO_PASSWORD,
    SITE_URL,
)
from app.db import SessionLocal, get_db
from app.models import (
    ClassMeeting,
    ClassMembership,
    ClassStatus,
    ExtraClass,
    MediaAsset,
    NewsAudience,
    NewsPost,
)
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
    if request.url.path.startswith(("/api", "/static", "/media", "/healthz")):
        return
    request.state.goatcounter_code = get_goatcounter_code(db, GOATCOUNTER_CODE)


def _bootstrap_superadmin() -> None:
    """Create the first administrator from environment variables, once.

    Credentials never live in the repository: with the two variables unset this
    is a no-op, so a deployment can never inherit a known password.
    """
    if not (BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD):
        return

    from app.models import Role, User, UserStatus
    from app.security import hash_password

    with SessionLocal() as db:
        if db.scalar(select(User).where(User.email == BOOTSTRAP_ADMIN_EMAIL)):
            return
        db.add(
            User(
                email=BOOTSTRAP_ADMIN_EMAIL,
                full_name=BOOTSTRAP_ADMIN_NAME or "Administrator",
                password_hash=hash_password(BOOTSTRAP_ADMIN_PASSWORD),
                role=Role.SUPERADMIN,
                status=UserStatus.ACTIVE,
            )
        )
        db.commit()


def _seed_demo_content() -> None:
    """Development only: demo accounts, sample clubs and launch news.

    Runs only when ``SEED_DEMO=1``. Production keeps whatever real content
    administrators created instead of being reset on every deploy.
    """
    from app.models import NewsPost, Role, User, UserStatus
    from app.security import hash_password
    from app.services import utcnow

    with SessionLocal() as db:

        def _ensure_user(
            *, email: str, full_name: str, password: str, role: Role
        ) -> User:
            existing = db.scalar(select(User).where(User.email == email))
            if existing is not None:
                return existing
            user = User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                role=role,
                status=UserStatus.ACTIVE,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            return user

        superadmin = _ensure_user(
            email="demo.admin@smbuclubs.local",
            full_name="Demo Administrator",
            password=SEED_DEMO_PASSWORD,
            role=Role.SUPERADMIN,
        )
        _ensure_user(
            email="demo.student@smbuclubs.local",
            full_name="Demo Student",
            password=SEED_DEMO_PASSWORD,
            role=Role.STUDENT,
        )

        def _ensure_club(
            *,
            code: str,
            title: str,
            category: str,
            teacher: str,
            location: str,
            description: str,
            i18n: dict,
        ) -> None:
            if db.scalar(select(ExtraClass).where(ExtraClass.code == code)):
                return
            db.add(
                ExtraClass(
                    code=code,
                    title=title,
                    description=description,
                    category=category,
                    teacher_name=teacher,
                    capacity=30,
                    location=location,
                    status=ClassStatus.PUBLISHED,
                    created_by_id=superadmin.id,
                    i18n=i18n,
                )
            )
            db.commit()

        _ensure_club(
            code="0001",
            title="Volleyball",
            category="Sports",
            teacher="Coach Anna Sergeevna",
            location="Gym A, Building 2",
            description="Weekly volleyball practice. Beginners welcome.",
            i18n={
                "ru": {"title": "Волейбол", "description": "Еженедельные тренировки."},
                "zh": {"title": "排球", "description": "每周训练，欢迎初学者。"},
            },
        )
        _ensure_club(
            code="0002",
            title="Debate Club",
            category="Academic",
            teacher="Dr. Viktor Petrov",
            location="Auditorium B, Main Building",
            description="Public speaking, argumentation and logic skills.",
            i18n={
                "ru": {"title": "Клуб дебатов", "description": "Ораторское искусство."},
                "zh": {"title": "辩论社", "description": "演讲与逻辑训练。"},
            },
        )
        _ensure_club(
            code="0003",
            title="Robotics",
            category="Engineering",
            teacher="Engineer Dmitri Kozlov",
            location="Lab 315, Engineering Wing",
            description="Build robots with Arduino and Raspberry Pi.",
            i18n={
                "ru": {"title": "Робототехника", "description": "Сборка роботов."},
                "zh": {"title": "机器人", "description": "Arduino 实战。"},
            },
        )

        launch_title = "A new website has launched — smbuclubs"
        if not db.scalar(select(NewsPost).where(NewsPost.title == launch_title)):
            db.add(
                NewsPost(
                    title=launch_title,
                    body=(
                        "SMBU Clubs — a portal for Shenzhen MSU-BIT students and "
                        "instructors to discover, join, and manage campus "
                        "extra-curricular clubs. On the home page you can browse "
                        "popular clubs, find clubs that match your interests, and "
                        "sign up for a spot in one click. News from the "
                        "administration keeps you up to date with upcoming events "
                        "and new club openings."
                    ),
                    image_url="/static/images/news-placeholder.svg",
                    i18n={
                        "ru": {
                            "title": "Запущен новый портал — smbuclubs",
                            "body": (
                                "SMBU Clubs — портал для студентов и преподавателей "
                                "университета, где можно находить клубы и секции, "
                                "записываться в них и управлять ими."
                            ),
                        },
                        "zh": {
                            "title": "新网站 smbuclubs 已上线",
                            "body": (
                                "SMBU Clubs 是深圳北理莫斯科大学的校园课外活动门户。"
                                "学生可以发现和加入社团，教师和管理员可以创建和管理社团。"
                            ),
                        },
                    },
                    audience="public",
                    pinned=True,
                    published_at=utcnow(),
                )
            )
            db.commit()

        admin_title = "Registration for the spring semester is now open"
        if not db.scalar(select(NewsPost).where(NewsPost.title == admin_title)):
            db.add(
                NewsPost(
                    title=admin_title,
                    body=(
                        "Spring semester club registration has opened. Students can "
                        "now sign up for extra-curricular activities through the home "
                        "page or the Find a Club section. Instructors — do not forget "
                        "to confirm your club's schedule before the start of classes."
                    ),
                    i18n={
                        "ru": {
                            "title": "Открыта регистрация на весенний семестр",
                            "body": (
                                "Регистрация на клубы весеннего семестра открыта. "
                                "Записаться можно на главной странице или в разделе "
                                "«Найти клуб»."
                            ),
                        },
                        "zh": {
                            "title": "春季学期注册已开放",
                            "body": "春季学期社团注册已开放。",
                        },
                    },
                    audience="public",
                    pinned=False,
                    published_at=utcnow(),
                )
            )
            db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Prepare the first administrator and optional demo content, then serve."""
    _bootstrap_superadmin()
    if SEED_DEMO:
        _seed_demo_content()
    yield


class UTF8JSONResponse(JSONResponse):
    """JSON responses declare their UTF-8 charset explicitly."""

    media_type = "application/json; charset=utf-8"


app = FastAPI(
    title=content.SITE_NAME,
    version="0.1.0",
    lifespan=lifespan,
    dependencies=[Depends(_load_analytics_code)],
    default_response_class=UTF8JSONResponse,
    # The schema is useful locally but tells strangers which routes exist, so
    # it is hidden unless EXPOSE_API_DOCS=1 is set explicitly.
    docs_url="/docs" if EXPOSE_API_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if EXPOSE_API_DOCS else None,
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(api_router)


@app.exception_handler(services.NotClassOwner)
async def class_not_owner(_: Request, exc: services.NotClassOwner) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(services.InvalidOwner)
async def invalid_class_owner(_: Request, exc: services.InvalidOwner) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(services.NotNewsAuthor)
async def news_not_author(_: Request, exc: services.NotNewsAuthor) -> JSONResponse:
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.get("/media/{token}", include_in_schema=False)
def media_asset(token: str, db: Session = Depends(get_db)) -> Response:
    """Serve an uploaded image from the database.

    The token never changes for an asset, so the response is cacheable forever;
    deleting a row is the only way to invalidate it.
    """
    asset = db.scalar(select(MediaAsset).where(MediaAsset.token == token))
    if asset is None:
        raise StarletteHTTPException(status_code=404, detail="Not found")
    return Response(
        content=asset.data,
        media_type=asset.content_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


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


def reset_rate_limits() -> None:
    """Drop the in-memory login counters; used by tests and after an incident."""
    _rate_buckets.clear()
    support.reset_rate_limits()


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
async def allow_head(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Serve HEAD requests from the matching GET route and drop the body."""
    if request.method == "HEAD" and not _STATIC_PATH.match(request.url.path):
        request.scope["method"] = "GET"
        response = await call_next(request)
        response.body = b""
        return response
    return await call_next(request)


@app.middleware("http")
async def add_security_headers(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)
    path = request.url.path
    # Static files keep stable names across deploys, so a browser that caches
    # them heuristically can render fresh HTML with stale CSS or JS. Force a
    # conditional revalidation on every load; the ETag still makes it cheap.
    response.headers.setdefault("Cache-Control", "no-cache")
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
        if request.headers.get("x-forwarded-proto", request.url.scheme) == "https":
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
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
        if response.status_code == 401:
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
        return JSONResponse(
            status_code=405, content={"detail": exc.detail}, headers=exc.headers
        )
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    if request.url.path.startswith("/api/"):
        # JSON clients must not receive an HTML error page.
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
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
            "localized": lambda value, i18n_dict, field, default=None: i18n.localize_value(
                value, i18n_dict, locale, field
            ) or default,
            "site_emblem": "/static/images/og-preview.svg",
            "site_news_placeholder": "/static/images/news-placeholder.svg",
            "mail_enabled": mailer.configured(),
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
def sitemap_xml(db: Session = Depends(get_db)) -> Response:
    urls = [
        f"{SITE_URL}/",
        f"{SITE_URL}/classes",
    ]
    published = db.scalars(
        select(ExtraClass).where(ExtraClass.status == ClassStatus.PUBLISHED)
    ).all()
    for course in published:
        urls.append(f"{SITE_URL}/classes/{course.id}")
    site_news = db.scalars(
        select(NewsPost).where(
            NewsPost.audience == NewsAudience.PUBLIC,
            NewsPost.class_id.is_(None),
        )
    ).all()
    for post in site_news:
        urls.append(f"{SITE_URL}/news/{post.id}")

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
        # First compute member counts for ALL published clubs so we can rank
        all_ids = [
            c.id
            for c in db.scalars(select(ExtraClass).where(published)).all()
        ]
        counts_rows = db.execute(
            select(ClassMembership.class_id, ClassMembership.role, func.count())
            .where(ClassMembership.class_id.in_(all_ids))
            .group_by(ClassMembership.class_id, ClassMembership.role)
        ).all()
        counts_map: dict[int, dict[str, int]] = {cid: {"member": 0, "visitor": 0} for cid in all_ids}
        for cid, role, cnt in counts_rows:
            key = "member" if role.value == "member" else "visitor"
            counts_map[cid][key] = cnt

        # Pick top 3 clubs with available spots, ranked by member_count desc
        clubs_with_capacity = []
        for cid in all_ids:
            club = db.get(ExtraClass, cid)
            if club is None:
                continue
            m_count = counts_map[cid]["member"]
            # Has spots if no capacity limit OR member_count < capacity
            has_spots = club.capacity is None or m_count < club.capacity
            if has_spots:
                clubs_with_capacity.append((m_count, club))
        clubs_with_capacity.sort(key=lambda x: x[0], reverse=True)
        ranked = [c for _, c in clubs_with_capacity[:3]]
        ranked_ids = [club.id for club in ranked]
        # Eager-load meetings + annotate membership counts
        db.execute(
            select(ExtraClass).where(ExtraClass.id.in_(ranked_ids))
        )  # ensure identity map
        from sqlalchemy.orm import selectinload
        clubs = db.scalars(
            select(ExtraClass)
            .where(ExtraClass.id.in_(ranked_ids))
            .options(selectinload(ExtraClass.meetings))
        ).all()
        rank = {club.id: position for position, club in enumerate(ranked)}
        clubs = sorted(clubs, key=lambda club: rank.get(club.id, len(rank)))
        creator_ids = {c.created_by_id for c in clubs if c.created_by_id is not None}
        creators: dict[int, str] = {}
        if creator_ids:
            from app.models import User as _User
            creators = {
                u.id: u.full_name
                for u in db.scalars(select(_User).where(_User.id.in_(creator_ids))).all()
            }
        for club in clubs:
            club.created_by_name = creators.get(club.created_by_id) if club.created_by_id else None
            club.member_count = counts_map.get(club.id, {}).get("member", 0)
        stats = {
            "clubs": db.scalar(
                select(func.count()).select_from(ExtraClass).where(published)
            )
            or 0,
            "members": db.scalar(
                select(func.count(func.distinct(ClassMembership.user_id)))
                .join(ExtraClass, ExtraClass.id == ClassMembership.class_id)
                .where(published)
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
    locale = request.state.locale
    page_title = i18n.translate(locale, "classes.heading")
    with SessionLocal() as db:
        course = db.get(ExtraClass, class_id)
        if course is not None and course.status == ClassStatus.PUBLISHED:
            page_title = (
                i18n.localize_value(course.title, course.i18n, locale, "title")
                or course.title
            )
    return render(
        request,
        "class_detail.html",
        active="search",
        class_id=class_id,
        page_title=page_title,
    )


@app.get("/news/{news_id}", response_class=HTMLResponse)
def news_detail(request: Request, news_id: int) -> HTMLResponse:
    return render(request, "news_detail.html", active="home", news_id=news_id)


@app.get("/my-classes", response_class=HTMLResponse)
def my_classes(request: Request) -> HTMLResponse:
    return render(request, "my_classes.html", active="my_classes")


@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request) -> HTMLResponse:
    return render(request, "admin.html", active="admin")


def _stub(request: Request, key: str) -> HTMLResponse:
    page = content.STUB_PAGES[key]
    return render(request, "stub.html", active=page["nav"], page=page)
