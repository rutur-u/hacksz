"""Registration, login, logout, email confirmation and password recovery."""

from __future__ import annotations

import time
from datetime import timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app import schemas, services
from app.api.deps import get_current_user
from app.config import COOKIE_SECURE, SESSION_COOKIE_NAME, SESSION_TTL
from app.db import get_db
from app.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

# Per-account lockout. The proxy-level limiter in app.main counts requests per
# IP, but that key is spoofable through X-Forwarded-For, so a targeted password
# guess can dodge it. Counting failures against the identifier itself closes
# that gap: rotating IPs no longer resets the budget.
LOGIN_FAILURE_LIMIT = 5
LOGIN_FAILURE_WINDOW_SECONDS = 300.0
_login_failures: dict[str, list[float]] = {}


def _failed_logins(identifier: str) -> list[float]:
    """Failures for this identifier inside the window, pruned in place."""
    key = identifier.strip().lower()
    now = time.monotonic()
    attempts = [
        stamp
        for stamp in _login_failures.get(key, [])
        if now - stamp < LOGIN_FAILURE_WINDOW_SECONDS
    ]
    if attempts:
        _login_failures[key] = attempts
    else:
        _login_failures.pop(key, None)
    return attempts


def _too_many_attempts() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many sign-in attempts. Try again later.",
        headers={"Retry-After": str(int(LOGIN_FAILURE_WINDOW_SECONDS))},
    )


def _start_session(response: Response, user: User, db: Session) -> None:
    """Issue the cookie for an account that has just proven who it is."""
    token, expires_at = services.create_session(db, user)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=int(SESSION_TTL.total_seconds()),
        expires=expires_at.replace(tzinfo=timezone.utc),
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )


@router.post("/register", response_model=schemas.UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: schemas.RegisterRequest, db: Session = Depends(get_db)) -> User:
    try:
        return services.register_student(db, payload)
    except services.EmailAlreadyRegistered as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc
    except services.StudentNumberAlreadyRegistered as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student number is already registered",
        ) from exc
    except services.RegistrationConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account conflicts with an existing one",
        ) from exc
    except services.ServiceError as exc:
        if "Username already taken" in str(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This username is already taken",
            ) from exc
        raise


@router.post("/login", response_model=schemas.UserOut)
def login(
    payload: schemas.LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> User:
    identifier = str(payload.identifier)
    failures = _failed_logins(identifier)
    if len(failures) >= LOGIN_FAILURE_LIMIT:
        raise _too_many_attempts()

    try:
        user = services.authenticate(db, identifier, payload.password)
    except services.EmailNotVerified as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Confirm your email address before signing in",
        ) from exc
    if user is None:
        failures.append(time.monotonic())
        _login_failures[identifier.strip().lower()] = failures
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email/username or password",
        )
    _login_failures.pop(identifier.strip().lower(), None)

    _start_session(response, user, db)
    return user


@router.post("/verify-email", response_model=schemas.UserOut)
def verify_email(
    payload: schemas.VerifyEmailRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> User:
    """Confirm the address with the six-digit code and sign the person in."""
    try:
        user = services.verify_email(db, str(payload.email), payload.code)
    except services.InvalidEmailCode as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This code is wrong or has expired. Ask for a new one.",
        ) from exc
    _start_session(response, user, db)
    return user


@router.post(
    "/resend-verification",
    response_model=schemas.MessageOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def resend_verification(
    payload: schemas.EmailRequest, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    """Send another code; the answer never says whether the address exists."""
    services.resend_verification_code(db, str(payload.email))
    return schemas.MessageOut(
        detail="If this address still needs confirming, a new code is on its way."
    )


@router.post(
    "/forgot-password",
    response_model=schemas.MessageOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def forgot_password(
    payload: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    """Start a password reset; the answer never says whether the address exists."""
    services.request_password_reset(db, str(payload.email))
    return schemas.MessageOut(
        detail="If that address has an account, a recovery link is on its way."
    )


@router.post("/reset-password", response_model=schemas.MessageOut)
def reset_password(
    payload: schemas.ResetPasswordRequest, db: Session = Depends(get_db)
) -> schemas.MessageOut:
    """Set a new password from the emailed link and close every open session."""
    try:
        services.reset_password_with_token(db, payload.token, payload.password)
    except services.InvalidResetToken as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This link is wrong or has expired. Request a new one.",
        ) from exc
    return schemas.MessageOut(detail="Password updated. Sign in with the new one.")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        services.revoke_session(db, token)
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")


@router.get("/me", response_model=schemas.MeOut)
def me(user: User = Depends(get_current_user)) -> schemas.MeOut:
    return schemas.MeOut.model_validate(
        {
            "user": user,
            "student_profile": user.student_profile,
            "admin_profile": user.admin_profile,
        }
    )
