"""Support chat endpoint; the assistant itself lives in ``app.support``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app import schemas, support
from app.db import get_db

router = APIRouter(prefix="/support", tags=["support"])


def _client_key(request: Request) -> str:
    """Render forwards the visitor IP; fall back to the socket in development."""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("x-real-ip", "")
    if real_ip:
        return real_ip.strip()
    if request.client is not None:
        return request.client.host or "unknown"
    return "unknown"


@router.post("/chat", response_model=schemas.SupportChatResponse)
def chat(
    payload: schemas.SupportChatRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.SupportChatResponse:
    """One question, one short answer grounded in the published catalogue."""
    if not support.enabled():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Support assistant is not configured yet.",
        )
    if support.is_rate_limited(f"support:{_client_key(request)}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many questions. Please wait a minute.",
            headers={"Retry-After": "60"},
        )

    locale = getattr(request.state, "locale", None) or payload.locale or "en"
    history = [turn.model_dump() for turn in payload.history]
    try:
        reply = support.answer(payload.message, history, locale, db)
    except support.SupportFailed:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The assistant is unavailable right now. Please try again later.",
        ) from None
    return schemas.SupportChatResponse(reply=reply)
