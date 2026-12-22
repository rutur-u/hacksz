"""Business rules for accounts, the admin-approval flow, classes and news.

Routers stay thin; anything that must hold true regardless of the caller lives here.
"""

from __future__ import annotations

import secrets

from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import mailer, schemas, translation
from app.config import (
    EMAIL_CODE_MAX_ATTEMPTS,
    EMAIL_CODE_TTL,
    EMAIL_RESEND_COOLDOWN,
    PASSWORD_RESET_TTL,
    SESSION_TTL,
    SITE_URL,
)
from app.models import (
    AdminApplication,
    AdminProfile,
    ApplicationStatus,
    AuditLog,
    AuthSession,
    ClassMeeting,
    ClassMembership,
    ClassStatus,
    ClubRole,
    EmailToken,
    EmailTokenKind,
    ExtraClass,
    MeetingAudience,
    MeetingSignup,
    NewsAudience,
    NewsPost,
    Role,
    SiteSetting,
    StudentProfile,
    User,
    UserStatus,
    utcnow,
)
from app.security import hash_password, hash_token, new_session_token, verify_password

# Ambiguous characters (0/O, 1/l/I) are left out so a password read out loud
# by an administrator is not mistyped.
_PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class ServiceError(Exception):
    """Base class for expected failures that routers translate into HTTP errors."""


class EmailAlreadyRegistered(ServiceError):
    def __init__(self, email: str) -> None:
        super().__init__(f"Email already registered: {email}")
        self.email = email


class StudentNumberAlreadyRegistered(ServiceError):
    """The student number is unique across profiles; the database enforces it."""

    def __init__(self, student_number: str) -> None:
        super().__init__(f"Student number already registered: {student_number}")


class EmailNotVerified(ServiceError):
    """The account exists and the password matched, but the address is unconfirmed."""

    def __init__(self, email: str) -> None:
        super().__init__(f"Email not verified: {email}")
        self.email = email


class InvalidEmailCode(ServiceError):
    """The confirmation code is wrong, expired or already used."""


class InvalidResetToken(ServiceError):
    """The password-recovery link is wrong, expired or already used."""


class RegistrationConflict(ServiceError):
    """A unique column was taken between the check and the insert."""


class PendingApplicationExists(ServiceError):
    pass


class ApplicationAlreadyExists(ServiceError):
    """One administrator application per account, including rejected ones."""

    pass


class ApplicationNotFound(ServiceError):
    pass


class NotNewsAuthor(ServiceError):
    """Campus news may only be changed by its author or a superadmin."""

    def __init__(self, news_id: int) -> None:
        super().__init__(
            f"Campus news {news_id} can only be changed by its author or a superadmin"
        )
        self.news_id = news_id


class ApplicationAlreadyDecided(ServiceError):
    pass


class ClassCodeTaken(ServiceError):
    def __init__(self, code: str) -> None:
        super().__init__(f"Class code already in use: {code}")
        self.code = code


class ClassCodeExhausted(ServiceError):
    """All 9999 four-digit club codes are in use."""

    def __init__(self) -> None:
        super().__init__("All club codes are exhausted (max 9999). "
                         "Delete unused clubs or ask the administrator.")


class ClassCodeContention(ServiceError):
    """Concurrent creation won the race — retry the request."""

    def __init__(self) -> None:
        super().__init__("A club with this code was created at the same time. "
                         "Please try again.")


class ClassNotFound(ServiceError):
    pass


class NotClassOwner(ServiceError):
    """A staff member tried to change a class that belongs to someone else."""

    def __init__(self, class_id: int) -> None:
        super().__init__(f"Class {class_id} is managed by another administrator")
        self.class_id = class_id


class InvalidOwner(ServiceError):
    """The requested class owner is not an existing staff account."""

    def __init__(self, owner_id: int) -> None:
        super().__init__(f"User {owner_id} cannot own a class")
        self.owner_id = owner_id


class MeetingNotFound(ServiceError):
    pass


class MeetingSlotTaken(ServiceError):
    pass


class InvalidMeetingTime(ServiceError):
    pass


class InvalidMeetingRange(ServiceError):
    """Bulk schedule range is malformed or too large to create in one go."""


class MeetingSignupForbidden(ServiceError):
    """Members-only events are reserved for club members."""


class SignupNotFound(ServiceError):
    pass


class NewsNotFound(ServiceError):
    pass


class UserNotFound(ServiceError):
    pass


class AlreadyAdmin(ServiceError):
    pass


class CannotGrantRole(ServiceError):
    pass


class NotAnAdmin(ServiceError):
    """The target account does not hold the admin role."""


class CannotRevokeRole(ServiceError):
    """The main admin (superadmin) role cannot be revoked."""


class ClassNotJoinable(ServiceError):
    pass


class MembershipExists(ServiceError):
    pass


class MembershipNotFound(ServiceError):
    pass


class InvalidNewsAudience(ServiceError):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _clean(value: str | None) -> str | None:
    """Treat blank optional fields as missing."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def log_event(
    db: Session,
    *,
    actor_id: int | None,
    action: str,
    entity_type: str,
    entity_id: int | None,
    payload: dict[str, object] | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
        )
    )


def register_student(db: Session, payload: schemas.RegisterRequest) -> User:
    email = normalize_email(str(payload.email))
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise EmailAlreadyRegistered(email)

    username = _clean(payload.username)
    if username is not None:
        if db.scalar(select(User.id).where(User.username == username.lower())) is not None:
            raise ServiceError(f"Username already taken: {username}")
        username = username.lower()

    student_number = _clean(payload.student_number)
    if student_number is not None and db.scalar(
        select(StudentProfile.student_number).where(
            StudentProfile.student_number == student_number
        )
    ) is not None:
        raise StudentNumberAlreadyRegistered(student_number)

    user = User(
        email=email,
        username=username,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        role=Role.STUDENT,
        # With a mail provider the address must be proven before the first
        # sign-in. Without one nobody could ever confirm, so the account opens
        # immediately and only staff can hand out passwords.
        status=UserStatus.PENDING if mailer.configured() else UserStatus.ACTIVE,
    )
    user.student_profile = StudentProfile(
        student_number=student_number,
        faculty=_clean(payload.faculty),
        study_year=payload.study_year,
        phone=_clean(payload.phone),
    )
    db.add(user)
    try:
        db.flush()
        log_event(
            db,
            actor_id=user.id,
            action="student.registered",
            entity_type="user",
            entity_id=user.id,
        )
        db.commit()
    except IntegrityError as exc:
        # Two registrations raced past the checks above; the database still
        # rejected the duplicate, so report a conflict instead of a 500.
        db.rollback()
        raise RegistrationConflict("Registration conflicted with an existing account") from exc
    db.refresh(user)
    if user.status == UserStatus.PENDING:
        send_verification_code(db, user)
    return user


def authenticate(db: Session, identifier: str, password: str) -> User | None:
    from sqlalchemy import func as _func

    identifier = identifier.strip()
    normalized_email = normalize_email(identifier)
    normalized_username = identifier.lower()
    if "@" in identifier:
        user = db.scalar(
            select(User).where(_func.lower(User.email) == normalized_email)
        )
    else:
        # Try username first, then exact-match email, then email prefix
        # (user typed "1220250006" instead of full "1220250006@smbu.edu.cn").
        user = db.scalar(select(User).where(User.username == normalized_username))
        if user is None:
            user = db.scalar(
                select(User).where(_func.lower(User.email) == normalized_username)
            )
        if user is None:
            prefix_match = normalized_username + "@%"
            user = db.scalar(
                select(User).where(_func.lower(User.email).like(prefix_match))
            )
    if user is None or not verify_password(password, user.password_hash):
        return None
    if user.status == UserStatus.PENDING:
        # The password is right; the address is not confirmed yet. The router
        # answers 403 so the client can offer the confirmation form again.
        raise EmailNotVerified(user.email)
    if user.status != UserStatus.ACTIVE:
        return None
    return user


def create_session(db: Session, user: User) -> tuple[str, datetime]:
    token = new_session_token()
    now = utcnow()
    expires_at = now + SESSION_TTL
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_token(token),
            created_at=now,
            expires_at=expires_at,
            last_used_at=now,
        )
    )
    user.last_login_at = now
    log_event(db, actor_id=user.id, action="auth.login", entity_type="user", entity_id=user.id)
    db.commit()
    return token, expires_at


def revoke_session(db: Session, token: str) -> None:
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == hash_token(token),
            AuthSession.revoked_at.is_(None),
        )
    )
    if session is None:
        return
    session.revoked_at = utcnow()
    log_event(
        db,
        actor_id=session.user_id,
        action="auth.logout",
        entity_type="auth_session",
        entity_id=session.id,
    )
    db.commit()


def reset_user_password(db: Session, user_id: int, actor: User) -> str:
    """Give the account a fresh random password and sign its older sessions out.

    Staff hand the password over in person. People who forget theirs use the
    emailed recovery link instead (``request_password_reset``).
    """
    user = db.get(User, user_id)
    if user is None:
        raise UserNotFound(user_id)
    password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(14))
    user.password_hash = hash_password(password)
    _revoke_sessions(db, user.id, utcnow())
    log_event(
        db,
        actor_id=actor.id,
        action="user.password_reset",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return password


def _revoke_sessions(db: Session, user_id: int, now: datetime) -> None:
    """Close every open session of an account; the caller commits."""
    sessions = db.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)
        )
    ).all()
    for session in sessions:
        session.revoked_at = now


def _find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(
        select(User).where(func.lower(User.email) == normalize_email(email))
    )


def _new_email_code() -> str:
    """Six digits, leading zeros kept: easy to retype from a phone."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _seconds_since_last_message(
    db: Session, user_id: int, kind: EmailTokenKind
) -> float | None:
    created = db.scalar(
        select(EmailToken.created_at)
        .where(EmailToken.user_id == user_id, EmailToken.kind == kind)
        .order_by(EmailToken.created_at.desc())
    )
    if created is None:
        return None
    return (utcnow() - created).total_seconds()


def _issue_token(
    db: Session, user: User, kind: EmailTokenKind, raw_token: str, ttl: timedelta
) -> None:
    """Store a hashed token and retire older ones, so only the newest works."""
    now = utcnow()
    previous = db.scalars(
        select(EmailToken).where(
            EmailToken.user_id == user.id,
            EmailToken.kind == kind,
            EmailToken.used_at.is_(None),
        )
    ).all()
    for token in previous:
        token.used_at = now
    db.add(
        EmailToken(
            user_id=user.id,
            kind=kind,
            code_hash=hash_token(raw_token),
            created_at=now,
            expires_at=now + ttl,
        )
    )
    db.commit()


def _within_cooldown(db: Session, user_id: int, kind: EmailTokenKind) -> bool:
    """True when a message of this kind went out moments ago.

    Callers answer as if the message was sent, so a rapid second request
    neither floods the mailbox nor tells an outsider that the address exists.
    """
    age = _seconds_since_last_message(db, user_id, kind)
    return age is not None and age < EMAIL_RESEND_COOLDOWN


def send_verification_code(db: Session, user: User) -> bool:
    """Mail a fresh confirmation code; False when the cooldown swallowed it."""
    if _within_cooldown(db, user.id, EmailTokenKind.VERIFY):
        return False
    code = _new_email_code()
    _issue_token(db, user, EmailTokenKind.VERIFY, code, EMAIL_CODE_TTL)
    log_event(
        db,
        actor_id=user.id,
        action="auth.verification_sent",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return mailer.send_verification_code(user.email, user.full_name, code)


def resend_verification_code(db: Session, email: str) -> None:
    """Send another code when the address belongs to an unconfirmed account."""
    user = _find_user_by_email(db, email)
    if user is None or user.status != UserStatus.PENDING:
        return
    send_verification_code(db, user)


def verify_email(db: Session, email: str, code: str) -> User:
    """Confirm an address with its six-digit code and activate the account."""
    user = _find_user_by_email(db, email)
    if user is None:
        raise InvalidEmailCode("This code is not valid any more")

    token = db.scalar(
        select(EmailToken)
        .where(
            EmailToken.user_id == user.id,
            EmailToken.kind == EmailTokenKind.VERIFY,
            EmailToken.used_at.is_(None),
        )
        .order_by(EmailToken.created_at.desc())
    )
    now = utcnow()
    if token is None or token.expires_at <= now:
        raise InvalidEmailCode("This code is not valid any more")

    if token.code_hash != hash_token(code.strip()):
        token.attempts += 1
        if token.attempts >= EMAIL_CODE_MAX_ATTEMPTS:
            # Too many guesses: the code dies and a new one must be requested.
            token.used_at = now
        db.commit()
        raise InvalidEmailCode("This code is not valid any more")

    token.used_at = now
    if user.status == UserStatus.PENDING:
        user.status = UserStatus.ACTIVE
    if user.email_verified_at is None:
        user.email_verified_at = now
    log_event(
        db,
        actor_id=user.id,
        action="auth.email_verified",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    return user


def request_password_reset(db: Session, email: str) -> None:
    """Mail a recovery link when the address has an account.

    Silently does nothing otherwise, so the endpoint cannot be used to find out
    which addresses are registered.
    """
    user = _find_user_by_email(db, email)
    if user is None or user.status == UserStatus.SUSPENDED:
        return
    if _within_cooldown(db, user.id, EmailTokenKind.RESET):
        return
    raw_token = new_session_token()
    _issue_token(db, user, EmailTokenKind.RESET, raw_token, PASSWORD_RESET_TTL)
    log_event(
        db,
        actor_id=user.id,
        action="auth.password_reset_requested",
        entity_type="user",
        entity_id=user.id,
    )
    db.commit()
    mailer.send_password_reset(
        user.email, user.full_name, f"{SITE_URL}/register?reset_token={raw_token}"
    )


def reset_password_with_token(db: Session, raw_token: str, new_password: str) -> User:
    """Set a new password from an emailed link and sign every session out."""
    now = utcnow()
    token = db.scalar(
        select(EmailToken).where(
            EmailToken.kind == EmailTokenKind.RESET,
            EmailToken.code_hash == hash_token(raw_token.strip()),
            EmailToken.used_at.is_(None),
            EmailToken.expires_at > now,
        )
    )
    if token is None:
        raise InvalidResetToken("This link is no longer valid")
    user = db.get(User, token.user_id)
    if user is None or user.status == UserStatus.SUSPENDED:
        raise InvalidResetToken("This link is no longer valid")

    token.used_at = now
    user.password_hash = hash_password(new_password)
    # Opening the link proves the mailbox, so a pending account can finish
    # signing up this way instead of hunting for the six-digit code.
    if user.status == UserStatus.PENDING:
        user.status = UserStatus.ACTIVE
    if user.email_verified_at is None:
        user.email_verified_at = now
    _revoke_sessions(db, user.id, now)
    log_event(
        db,
        actor_id=user.id,
        action="user.password_reset",
        entity_type="user",
        entity_id=user.id,
        payload={"source": "email_link"},
    )
    db.commit()
    return user



def submit_admin_application(
    db: Session, user: User, payload: schemas.AdminApplicationCreate
) -> AdminApplication:
    existing = db.scalar(
        select(AdminApplication.id).where(AdminApplication.user_id == user.id)
    )
    if existing is not None:
        raise ApplicationAlreadyExists()

    application = AdminApplication(
        user_id=user.id,
        requested_position=payload.requested_position.strip(),
        department=_clean(payload.department),
        motivation=payload.motivation.strip(),
    )
    db.add(application)
    db.flush()
    log_event(
        db,
        actor_id=user.id,
        action="admin_application.submitted",
        entity_type="admin_application",
        entity_id=application.id,
    )
    db.commit()
    db.refresh(application)
    return application


def decide_application(
    db: Session,
    application_id: int,
    reviewer: User,
    *,
    approve: bool,
    note: str | None,
) -> AdminApplication:
    application = db.get(AdminApplication, application_id)
    if application is None:
        raise ApplicationNotFound(application_id)
    if application.status != ApplicationStatus.PENDING:
        raise ApplicationAlreadyDecided(application_id)

    now = utcnow()
    application.status = ApplicationStatus.APPROVED if approve else ApplicationStatus.REJECTED
    application.reviewed_by_id = reviewer.id
    application.reviewed_at = now
    application.decision_note = _clean(note)

    if approve:
        applicant = application.applicant
        applicant.role = Role.ADMIN
        applicant.status = UserStatus.ACTIVE
        if applicant.admin_profile is None:
            applicant.admin_profile = AdminProfile(
                position=application.requested_position,
                department=application.department,
                approved_by_id=reviewer.id,
                approved_at=now,
                note=application.decision_note,
            )
        else:
            applicant.admin_profile.position = application.requested_position
            applicant.admin_profile.approved_by_id = reviewer.id
            applicant.admin_profile.approved_at = now

    log_event(
        db,
        actor_id=reviewer.id,
        action="admin_application.approved" if approve else "admin_application.rejected",
        entity_type="admin_application",
        entity_id=application.id,
        payload={"user_id": application.user_id},
    )
    db.commit()
    db.refresh(application)
    return application


def grant_admin(
    db: Session, target_user_id: int, actor: User, payload: schemas.AdminGrantRequest
) -> User:
    """The main admin promotes a person directly, without an application."""
    user = db.get(User, target_user_id)
    if user is None:
        raise UserNotFound(target_user_id)
    if user.role == Role.SUPERADMIN:
        raise CannotGrantRole()
    if user.role == Role.ADMIN:
        raise AlreadyAdmin(target_user_id)

    now = utcnow()
    user.role = Role.ADMIN
    user.admin_profile = AdminProfile(
        position=payload.position.strip(),
        department=_clean(payload.department),
        approved_by_id=actor.id,
        approved_at=now,
        note="Granted directly by the main admin",
    )
    log_event(
        db,
        actor_id=actor.id,
        action="admin.granted",
        entity_type="user",
        entity_id=user.id,
        payload={"position": user.admin_profile.position},
    )
    db.commit()
    db.refresh(user)
    return user


def revoke_admin(db: Session, target_user_id: int, actor: User) -> tuple[User, int]:
    """The main admin turns an admin back into a student.

    Active sessions are revoked immediately, the admin profile is removed, and
    clubs owned by that admin are reassigned to the acting main admin so they
    never stay with an account that can no longer manage them.
    """
    user = db.get(User, target_user_id)
    if user is None:
        raise UserNotFound(target_user_id)
    if user.role == Role.SUPERADMIN:
        raise CannotRevokeRole()
    if user.role != Role.ADMIN:
        raise NotAnAdmin()

    now = utcnow()
    user.role = Role.STUDENT
    profile = user.admin_profile
    if profile is not None:
        db.delete(profile)
    sessions = db.scalars(
        select(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None)
        )
    ).all()
    for session in sessions:
        session.revoked_at = now
    reassigned = db.execute(
        update(ExtraClass)
        .where(ExtraClass.created_by_id == user.id)
        .values(created_by_id=actor.id)
    ).rowcount or 0
    log_event(
        db,
        actor_id=actor.id,
        action="admin.revoked",
        entity_type="user",
        entity_id=user.id,
        payload={"reassigned_clubs": reassigned},
    )
    db.commit()
    db.refresh(user)
    return user, reassigned


def join_class(db: Session, class_id: int, user: User) -> ClassMembership:
    """A person joins a published club as a visitor; staff may promote them later."""
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise ClassNotFound(class_id)
    if course.status != ClassStatus.PUBLISHED:
        raise ClassNotJoinable(class_id)

    existing = db.scalar(
        select(ClassMembership.id).where(
            ClassMembership.class_id == class_id,
            ClassMembership.user_id == user.id,
        )
    )
    if existing is not None:
        raise MembershipExists()

    membership = ClassMembership(class_id=class_id, user_id=user.id, role=ClubRole.VISITOR)
    db.add(membership)
    db.flush()
    log_event(
        db,
        actor_id=user.id,
        action="class_membership.joined",
        entity_type="class_membership",
        entity_id=membership.id,
        payload={"class_id": class_id, "role": membership.role.value},
    )
    db.commit()
    db.refresh(membership)
    return membership


def leave_class(db: Session, class_id: int, user: User) -> None:
    """A signed-in person removes their own membership (visitor or member)."""
    membership = db.scalar(
        select(ClassMembership).where(
            ClassMembership.class_id == class_id,
            ClassMembership.user_id == user.id,
        )
    )
    if membership is None:
        raise MembershipNotFound(user.id)

    log_event(
        db,
        actor_id=user.id,
        action="class_membership.left",
        entity_type="class_membership",
        entity_id=membership.id,
        payload={"class_id": class_id, "role": membership.role.value},
    )
    db.delete(membership)
    db.commit()


def set_membership_role(
    db: Session, class_id: int, target_user_id: int, actor: User, role: ClubRole
) -> ClassMembership:
    """Staff promote a visitor to member (or move a member back)."""
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    membership = db.scalar(
        select(ClassMembership).where(
            ClassMembership.class_id == class_id,
            ClassMembership.user_id == target_user_id,
        )
    )
    if membership is None:
        raise MembershipNotFound(target_user_id)

    if membership.role != role:
        previous = membership.role
        membership.role = role
        log_event(
            db,
            actor_id=actor.id,
            action="class_membership.role_changed",
            entity_type="class_membership",
            entity_id=membership.id,
            payload={
                "class_id": class_id,
                "user_id": target_user_id,
                "from": previous.value,
                "to": role.value,
            },
        )
        db.commit()
        db.refresh(membership)
    return membership


def remove_membership(db: Session, class_id: int, target_user_id: int, actor: User) -> None:
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    membership = db.scalar(
        select(ClassMembership).where(
            ClassMembership.class_id == class_id,
            ClassMembership.user_id == target_user_id,
        )
    )
    if membership is None:
        raise MembershipNotFound(target_user_id)

    log_event(
        db,
        actor_id=actor.id,
        action="class_membership.removed",
        entity_type="class_membership",
        entity_id=membership.id,
        payload={"class_id": class_id, "user_id": target_user_id},
    )
    db.delete(membership)
    db.commit()


def _generate_next_class_code(db: Session) -> str:
    """Return the smallest unused 4-digit zero-padded club code.

    Gaps left by deletions are re-used. Codes above 9999 raise a clear error.
    Racy concurrent creations are handled by the unique constraint on the
    column — the caller retries on IntegrityError (see create_class).
    """
    existing = db.scalars(select(ExtraClass.code)).all()
    used: set[int] = set()
    for c in existing:
        if c and c.isdigit():
            try:
                used.add(int(c))
            except ValueError:
                pass
    # Smallest gap (including beyond max)
    next_num = 1
    while next_num <= 9999 and next_num in used:
        next_num += 1
    if next_num > 9999:
        raise ClassCodeExhausted()
    return f"{next_num:04d}"


def _resolve_owner(db: Session, owner_id: int | None) -> int | None:
    """Validate an optional class owner; None leaves the class unassigned."""
    if owner_id is None:
        return None
    owner = db.get(User, owner_id)
    if owner is None or owner.role not in (Role.ADMIN, Role.SUPERADMIN):
        raise InvalidOwner(owner_id)
    return owner.id


def ensure_can_manage(course: ExtraClass, actor: User) -> None:
    """Superadmins manage every class; other staff only the classes they own."""
    if actor.role == Role.SUPERADMIN or course.created_by_id == actor.id:
        return
    raise NotClassOwner(course.id)


def create_class(db: Session, actor: User, payload: schemas.ClassCreate) -> ExtraClass:
    # Server auto-generates the code. Any client-supplied value is ignored.
    code = _generate_next_class_code(db)

    course = ExtraClass(
        code=code,
        title=payload.title.strip(),
        description=_clean(payload.description),
        i18n=payload.i18n or None,
        category=_clean(payload.category),
        teacher_name=payload.teacher_name.strip(),
        teacher_contact=_clean(payload.teacher_contact),
        capacity=payload.capacity,
        location=_clean(payload.location),
        age_min=payload.age_min,
        age_max=payload.age_max,
        status=payload.status,
        images=list(payload.images) if payload.images else None,
        created_by_id=_resolve_owner(db, payload.owner_id),
    )
    db.add(course)
    db.flush()

    # Seed weekly meetings from the schedule array.
    from datetime import time as _time

    for seed in payload.meetings:
        end_time = seed.end_time or _time(
            seed.start_time.hour + 1 if seed.start_time.hour < 23 else 23,
            seed.start_time.minute,
        )
        if end_time <= seed.start_time:
            end_time = _time(seed.start_time.hour, seed.start_time.minute + 50)
        meeting = ClassMeeting(
            course=course,
            weekday=seed.weekday,
            start_time=seed.start_time,
            end_time=end_time,
            room=_clean(seed.room) or None,
            audience=seed.audience,
        )
        db.add(meeting)

    log_event(
        db,
        actor_id=actor.id,
        action="class.created",
        entity_type="extra_class",
        entity_id=course.id,
        payload={"code": code},
    )
    db.commit()

    if translation.translate_record(course, ("title", "description")):
        db.commit()

    # Auto-publish a news card announcing the new club.
    try:
        news = NewsPost(
            title=f"New club: {course.title}",
            body=f"Teacher: {course.teacher_name}",
            excerpt=None,
            class_id=course.id,
            audience="public",
            author_id=actor.id,
            published_at=utcnow(),
        )
        db.add(news)
        db.commit()
    except Exception:
        # Don't fail club creation if the news post can't be made.
        db.rollback()

    db.refresh(course)
    return course


def update_class(
    db: Session, class_id: int, actor: User, payload: schemas.ClassUpdate
) -> ExtraClass:
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise ClassNotFound(class_id)

    changes = payload.model_dump(exclude_unset=True)
    if "owner_id" in changes:
        course.created_by_id = _resolve_owner(db, changes.pop("owner_id"))
    changes = {
        field: value
        for field, value in changes.items()
        if not (value is None and field in ("title", "teacher_name", "status"))
    }
    for field in ("title", "teacher_name"):
        if changes.get(field) is not None:
            changes[field] = changes[field].strip()
    for field in ("description", "category"):
        if field in changes:
            changes[field] = _clean(changes[field])

    for field, value in changes.items():
        setattr(course, field, value)

    log_event(
        db,
        actor_id=actor.id,
        action="class.updated",
        entity_type="extra_class",
        entity_id=course.id,
        payload={"fields": sorted(changes)},
    )
    db.commit()

    if translation.translate_record(course, ("title", "description")):
        db.commit()

    db.refresh(course)
    return course


def archive_class(db: Session, class_id: int, actor: User) -> ExtraClass:
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise ClassNotFound(class_id)
    if course.status == ClassStatus.ARCHIVED:
        return course

    course.status = ClassStatus.ARCHIVED
    log_event(
        db,
        actor_id=actor.id,
        action="class.archived",
        entity_type="extra_class",
        entity_id=course.id,
    )
    db.commit()
    db.refresh(course)
    return course


def _get_class_or_raise(db: Session, class_id: int) -> ExtraClass:
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise ClassNotFound(class_id)
    return course


def _validate_times(start: time, end: time) -> None:
    if end <= start:
        raise InvalidMeetingTime()


def _ensure_slot_free(
    db: Session,
    class_id: int,
    weekday: int,
    start_time: time,
    *,
    event_date: date | None = None,
    exclude_id: int | None = None,
) -> None:
    """Weekly slots clash on weekday+time; dated events clash on date+time."""
    stmt = select(ClassMeeting.id).where(
        ClassMeeting.class_id == class_id,
        ClassMeeting.start_time == start_time,
    )
    if event_date is None:
        stmt = stmt.where(
            ClassMeeting.date.is_(None),
            ClassMeeting.weekday == weekday,
        )
    else:
        stmt = stmt.where(ClassMeeting.date == event_date)
    if exclude_id is not None:
        stmt = stmt.where(ClassMeeting.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise MeetingSlotTaken()


def create_meeting(
    db: Session, class_id: int, actor: User, payload: schemas.MeetingCreate
) -> ClassMeeting:
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    _validate_times(payload.start_time, payload.end_time)
    weekday = payload.date.weekday() if payload.date is not None else payload.weekday
    assert weekday is not None  # guaranteed by MeetingCreate validation
    _ensure_slot_free(
        db, class_id, weekday, payload.start_time, event_date=payload.date
    )

    meeting = ClassMeeting(
        class_id=class_id,
        weekday=weekday,
        date=payload.date,
        start_time=payload.start_time,
        end_time=payload.end_time,
        room=_clean(payload.room),
        note=_clean(payload.note),
        audience=payload.audience,
    )
    db.add(meeting)
    db.flush()
    log_event(
        db,
        actor_id=actor.id,
        action="class_meeting.created",
        entity_type="class_meeting",
        entity_id=meeting.id,
        payload={"class_id": class_id, "date": payload.date.isoformat() if payload.date else None},
    )
    db.commit()
    db.refresh(meeting)
    return meeting


def create_bulk_meetings(
    db: Session, class_id: int, actor: User, payload: schemas.MeetingBulkCreate
) -> tuple[int, int]:
    """Create dated events for every matching weekday in the range.

    ``interval_weeks`` skips whole weeks counted from the first week of the
    range, so ``interval_weeks=2`` schedules biweekly meetings. Existing
    date+time slots are skipped instead of failing the whole batch.
    """
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    _validate_times(payload.start_time, payload.end_time)
    if payload.end_date < payload.start_date:
        raise InvalidMeetingRange()

    total_days = (payload.end_date - payload.start_date).days
    if total_days > 400:
        raise InvalidMeetingRange()

    weekdays = set(payload.weekdays)
    existing = set(
        db.scalars(
            select(ClassMeeting.date).where(
                ClassMeeting.class_id == class_id,
                ClassMeeting.date.is_not(None),
                ClassMeeting.date >= payload.start_date,
                ClassMeeting.date <= payload.end_date,
                ClassMeeting.start_time == payload.start_time,
            )
        ).all()
    )

    created = 0
    skipped = 0
    current = payload.start_date
    end = payload.end_date
    while current <= end:
        week_index = (current - payload.start_date).days // 7
        matches = (
            current.weekday() in weekdays
            and week_index % payload.interval_weeks == 0
        )
        if matches:
            if current in existing:
                skipped += 1
            else:
                if created + skipped >= 500:
                    raise InvalidMeetingRange()
                db.add(
                    ClassMeeting(
                        class_id=class_id,
                        weekday=current.weekday(),
                        date=current,
                        start_time=payload.start_time,
                        end_time=payload.end_time,
                        room=_clean(payload.room),
                        note=_clean(payload.note),
                        audience=payload.audience,
                    )
                )
                existing.add(current)
                created += 1
        current += timedelta(days=1)

    if created:
        log_event(
            db,
            actor_id=actor.id,
            action="class_meetings.bulk_created",
            entity_type="extra_class",
            entity_id=class_id,
            payload={"created": created, "skipped": skipped},
        )
    db.commit()
    return created, skipped


def update_meeting(
    db: Session, class_id: int, meeting_id: int, actor: User, payload: schemas.MeetingUpdate
) -> ClassMeeting:
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    meeting = db.scalar(
        select(ClassMeeting).where(
            ClassMeeting.id == meeting_id, ClassMeeting.class_id == class_id
        )
    )
    if meeting is None:
        raise MeetingNotFound(meeting_id)

    changes = payload.model_dump(exclude_unset=True)
    changes = {
        field: value
        for field, value in changes.items()
        if not (value is None and field in ("weekday", "start_time", "end_time", "audience"))
    }
    event_date = changes.get("date", meeting.date)
    if "date" in changes and event_date is not None:
        changes["weekday"] = event_date.weekday()
    start = changes.get("start_time", meeting.start_time)
    end = changes.get("end_time", meeting.end_time)
    weekday = changes.get("weekday", meeting.weekday)
    if weekday is None:
        weekday = meeting.weekday
    _validate_times(start, end)
    if (
        weekday != meeting.weekday
        or start != meeting.start_time
        or event_date != meeting.date
    ):
        _ensure_slot_free(
            db,
            class_id,
            weekday,
            start,
            event_date=event_date,
            exclude_id=meeting.id,
        )

    for field in ("room", "note"):
        if field in changes:
            changes[field] = _clean(changes[field])
    for field, value in changes.items():
        setattr(meeting, field, value)

    log_event(
        db,
        actor_id=actor.id,
        action="class_meeting.updated",
        entity_type="class_meeting",
        entity_id=meeting.id,
        payload={"class_id": class_id, "fields": sorted(changes)},
    )
    db.commit()
    db.refresh(meeting)
    return meeting


def delete_meeting(db: Session, class_id: int, meeting_id: int, actor: User) -> None:
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    meeting = db.scalar(
        select(ClassMeeting).where(
            ClassMeeting.id == meeting_id, ClassMeeting.class_id == class_id
        )
    )
    if meeting is None:
        raise MeetingNotFound(meeting_id)

    log_event(
        db,
        actor_id=actor.id,
        action="class_meeting.deleted",
        entity_type="class_meeting",
        entity_id=meeting.id,
        payload={"class_id": class_id},
    )
    db.delete(meeting)
    db.commit()


def _get_meeting_or_raise(db: Session, class_id: int, meeting_id: int) -> ClassMeeting:
    meeting = db.scalar(
        select(ClassMeeting).where(
            ClassMeeting.id == meeting_id, ClassMeeting.class_id == class_id
        )
    )
    if meeting is None:
        raise MeetingNotFound(meeting_id)
    return meeting


def _can_access_meeting(
    db: Session, course: ExtraClass, meeting: ClassMeeting, user: User
) -> bool:
    """A student may sign up only for events of a published club they can see."""
    is_owner = user.role == Role.SUPERADMIN or course.created_by_id == user.id
    if course.status != ClassStatus.PUBLISHED and not is_owner:
        return False
    if meeting.audience == MeetingAudience.EVERYONE:
        return True
    if is_owner:
        return True
    membership = db.scalar(
        select(ClassMembership).where(
            ClassMembership.class_id == course.id,
            ClassMembership.user_id == user.id,
        )
    )
    return membership is not None and membership.role == ClubRole.MEMBER


def signup_meeting(
    db: Session, class_id: int, meeting_id: int, user: User
) -> MeetingSignup:
    """Mark the signed-in person as attending a meeting or event (idempotent)."""
    course = _get_class_or_raise(db, class_id)
    meeting = _get_meeting_or_raise(db, class_id, meeting_id)
    if not _can_access_meeting(db, course, meeting, user):
        raise MeetingSignupForbidden()

    existing = db.scalar(
        select(MeetingSignup).where(
            MeetingSignup.meeting_id == meeting.id,
            MeetingSignup.user_id == user.id,
        )
    )
    if existing is not None:
        return existing

    signup = MeetingSignup(meeting_id=meeting.id, user_id=user.id)
    db.add(signup)
    db.flush()
    log_event(
        db,
        actor_id=user.id,
        action="meeting_signup.created",
        entity_type="meeting_signup",
        entity_id=signup.id,
        payload={"class_id": class_id, "meeting_id": meeting.id},
    )
    db.commit()
    db.refresh(signup)
    return signup


def cancel_meeting_signup(
    db: Session, class_id: int, meeting_id: int, user: User
) -> None:
    """Remove the signed-in person's sign-up for a dated event."""
    _get_class_or_raise(db, class_id)
    meeting = _get_meeting_or_raise(db, class_id, meeting_id)
    signup = db.scalar(
        select(MeetingSignup).where(
            MeetingSignup.meeting_id == meeting.id,
            MeetingSignup.user_id == user.id,
        )
    )
    if signup is None:
        raise SignupNotFound()
    log_event(
        db,
        actor_id=user.id,
        action="meeting_signup.cancelled",
        entity_type="meeting_signup",
        entity_id=signup.id,
        payload={"class_id": class_id, "meeting_id": meeting.id},
    )
    db.delete(signup)
    db.commit()


def list_meeting_signups(
    db: Session, class_id: int, meeting_id: int, actor: User
) -> list[MeetingSignup]:
    """Club owners see who plans to attend one of their dated events."""
    course = _get_class_or_raise(db, class_id)
    ensure_can_manage(course, actor)
    _get_meeting_or_raise(db, class_id, meeting_id)
    return list(
        db.scalars(
            select(MeetingSignup)
            .where(MeetingSignup.meeting_id == meeting_id)
            .order_by(MeetingSignup.created_at)
        ).all()
    )


def my_events(db: Session, user: User) -> list[schemas.MyEventOut]:
    """Meetings and events the signed-in person signed up for, upcoming and past."""
    rows = db.execute(
        select(MeetingSignup, ClassMeeting, ExtraClass)
        .join(ClassMeeting, MeetingSignup.meeting_id == ClassMeeting.id)
        .join(ExtraClass, ClassMeeting.class_id == ExtraClass.id)
        .where(MeetingSignup.user_id == user.id)
    ).all()
    today = date.today()
    events: list[schemas.MyEventOut] = []
    for signup, meeting, course in rows:
        events.append(
            schemas.MyEventOut(
                meeting_id=meeting.id,
                class_id=course.id,
                class_title=course.title,
                date=meeting.date,
                weekday=meeting.weekday,
                start_time=meeting.start_time,
                end_time=meeting.end_time,
                room=meeting.room,
                note=meeting.note,
                audience=meeting.audience,
                signed_up_at=signup.created_at,
                is_past=meeting.date is not None and meeting.date < today,
            )
        )
    events.sort(
        key=lambda item: (
            item.date is None,
            item.date or date.max,
            item.weekday,
            item.start_time,
        )
    )
    return events


def _validate_news_scope(
    db: Session, class_id: int | None, audience: NewsAudience
) -> None:
    """Club news must point at an existing class; members-only news needs a club."""
    if audience == NewsAudience.MEMBERS and class_id is None:
        raise InvalidNewsAudience()
    if class_id is not None and db.get(ExtraClass, class_id) is None:
        raise ClassNotFound(class_id)


def _ensure_campus_news_author(post: NewsPost, actor: User) -> None:
    """Campus news belongs to the staff member who wrote it."""
    if actor.role != Role.SUPERADMIN and post.author_id != actor.id:
        raise NotNewsAuthor(post.id)


def create_news(db: Session, actor: User, payload: schemas.NewsCreate) -> NewsPost:
    _validate_news_scope(db, payload.class_id, payload.audience)
    if payload.class_id is not None:
        ensure_can_manage(db.get(ExtraClass, payload.class_id), actor)

    post = NewsPost(
        title=payload.title.strip(),
        body=payload.body.strip(),
        excerpt=_clean(payload.excerpt),
        image_url=_clean(payload.image_url),
        i18n=payload.i18n or None,
        class_id=payload.class_id,
        audience=payload.audience,
        author_id=actor.id,
        pinned=payload.pinned,
        published_at=utcnow(),
    )
    db.add(post)
    db.flush()
    log_event(
        db,
        actor_id=actor.id,
        action="news.published",
        entity_type="news_post",
        entity_id=post.id,
    )
    db.commit()

    if translation.translate_record(post, ("title", "body", "excerpt")):
        db.commit()

    db.refresh(post)
    return post


def update_news(
    db: Session, news_id: int, actor: User, payload: schemas.NewsUpdate
) -> NewsPost:
    post = db.get(NewsPost, news_id)
    if post is None:
        raise NewsNotFound(news_id)

    changes = payload.model_dump(exclude_unset=True)
    changes = {
        field: value
        for field, value in changes.items()
        if not (value is None and field in ("title", "body", "audience"))
    }
    class_id = changes.get("class_id", post.class_id)
    audience = changes.get("audience", post.audience)
    if post.class_id is None:
        _ensure_campus_news_author(post, actor)
    _validate_news_scope(db, class_id, audience)
    for scope_id in {post.class_id, class_id}:
        if scope_id is not None:
            ensure_can_manage(db.get(ExtraClass, scope_id), actor)

    for field in ("title", "body"):
        if changes.get(field) is not None:
            changes[field] = changes[field].strip()
    for field in ("excerpt", "image_url"):
        if field in changes:
            changes[field] = _clean(changes[field])
    for field, value in changes.items():
        setattr(post, field, value)

    log_event(
        db,
        actor_id=actor.id,
        action="news.updated",
        entity_type="news_post",
        entity_id=post.id,
        payload={"fields": sorted(changes)},
    )
    db.commit()

    if translation.translate_record(post, ("title", "body", "excerpt")):
        db.commit()

    db.refresh(post)
    return post


def delete_news(db: Session, news_id: int, actor: User) -> None:
    post = db.get(NewsPost, news_id)
    if post is None:
        raise NewsNotFound(news_id)
    if post.class_id is not None:
        ensure_can_manage(db.get(ExtraClass, post.class_id), actor)
    else:
        _ensure_campus_news_author(post, actor)

    log_event(
        db,
        actor_id=actor.id,
        action="news.deleted",
        entity_type="news_post",
        entity_id=post.id,
    )
    db.delete(post)
    db.commit()


# ---------------------------------------------------------------------------
# Runtime settings (editable from the admin panel)
# ---------------------------------------------------------------------------

GOATCOUNTER_SETTING = "goatcounter_code"


def site_settings(db: Session) -> dict[str, str]:
    """Every stored setting as a plain dict; absent keys are simply missing."""
    return {row.key: row.value for row in db.scalars(select(SiteSetting)).all()}


def get_goatcounter_code(db: Session, fallback: str = "") -> str:
    """Admin-set code wins over the environment; both empty means analytics off."""
    row = db.get(SiteSetting, GOATCOUNTER_SETTING)
    if row is not None and row.value.strip():
        return row.value.strip()
    return fallback


def set_goatcounter_code(db: Session, code: str) -> str:
    """Store the code, or clear it so the environment value applies again."""
    value = code.strip()
    row = db.get(SiteSetting, GOATCOUNTER_SETTING)
    if not value:
        if row is not None:
            db.delete(row)
            db.commit()
        return ""
    if row is None:
        row = SiteSetting(key=GOATCOUNTER_SETTING, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()
    return value
