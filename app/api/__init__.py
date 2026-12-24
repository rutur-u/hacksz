"""JSON API mounted under /api; the HTML pages stay untouched."""

from fastapi import APIRouter

from app.api import (
    admin_applications,
    admin_settings,
    admins,
    auth,
    classes,
    me,
    news,
    students,
    support,
    upload,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(admin_settings.router)
api_router.include_router(admin_applications.router)
api_router.include_router(students.router)
api_router.include_router(admins.router)
api_router.include_router(classes.router)
api_router.include_router(news.router)
api_router.include_router(upload.router)
api_router.include_router(support.router)
