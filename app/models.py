"""SQLAlchemy models for accounts, the class catalogue, news and the audit trail.

Scope note: this module owns users, profiles, classes, weekly meeting slots and
news posts. Student enrolments and the search ranking itself are still the search
teammate's work; the tables and indexes they need live here.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    JSON,
    LargeBinary,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    """Naive UTC timestamp; SQLite does not keep timezones."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role(StrEnum):
    STUDENT = "student"
    ADMIN = "admin"
    SUPERADMIN = "superadmin"


class UserStatus(StrEnum):
    # Registered but the address is not confirmed yet: no session is issued.
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"


class EmailTokenKind(StrEnum):
    VERIFY = "verify"
    RESET = "reset"


class ApplicationStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ClassStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class ClubRole(StrEnum):
    MEMBER = "member"
    VISITOR = "visitor"


class MeetingAudience(StrEnum):
    EVERYONE = "everyone"
    MEMBERS = "members"


class NewsAudience(StrEnum):
    PUBLIC = "public"
    MEMBERS = "members"


def enum_column(enum_class: type[StrEnum], name: str) -> Enum:
    """Store enum values as short strings instead of native database enums."""
    return Enum(
        enum_class,
        native_enum=False,
        length=20,
        values_callable=lambda members: [member.value for member in members],
        name=name,
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(60), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(enum_column(Role, "user_role"), default=Role.STUDENT)
    status: Mapped[UserStatus] = mapped_column(
        enum_column(UserStatus, "user_status"), default=UserStatus.ACTIVE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Null until the person proves they can read the mailbox they signed up with.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    student_profile: Mapped[StudentProfile | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    admin_profile: Mapped[AdminProfile | None] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
        foreign_keys="AdminProfile.user_id",
    )


class StudentProfile(Base):
    """Student-specific fields; the academic record lives here, not on User."""

    __tablename__ = "student_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    student_number: Mapped[str | None] = mapped_column(String(32), unique=True)
    faculty: Mapped[str | None] = mapped_column(String(120))
    study_year: Mapped[int | None]
    phone: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="student_profile")


class AdminProfile(Base):
    """Created only when the main admin approves an application."""

    __tablename__ = "admin_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[str] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(120))
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text)

    user: Mapped[User] = relationship(back_populates="admin_profile", foreign_keys=[user_id])


class AdminApplication(Base):
    """A student asks to become an admin; the main admin decides."""

    __tablename__ = "admin_applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    requested_position: Mapped[str] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(120))
    motivation: Mapped[str] = mapped_column(Text)
    status: Mapped[ApplicationStatus] = mapped_column(
        enum_column(ApplicationStatus, "application_status"),
        default=ApplicationStatus.PENDING,
        index=True,
    )
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    applicant: Mapped[User] = relationship(foreign_keys=[user_id], lazy="joined")

    __table_args__ = (Index("ix_admin_applications_user_status", "user_id", "status"),)


class AuthSession(Base):
    """One row per logged-in browser. The cookie holds the raw token, never the row."""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship()


class EmailToken(Base):
    """A single-use code or link mailed to an address.

    Serves both email confirmation (six-digit code) and password recovery
    (long random token in a link). Only the SHA-256 hash is stored, so a
    database leak cannot be replayed, and a used row keeps its timestamp
    instead of being deleted so the attempt stays auditable.
    """

    __tablename__ = "email_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[EmailTokenKind] = mapped_column(
        enum_column(EmailTokenKind, "email_token_kind"), index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), index=True)
    # Wrong guesses against this row; the row dies at the configured limit.
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped[User] = relationship()


class AuditLog(Base):
    """Append-only record of sensitive actions (approvals, suspensions)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(40))
    entity_id: Mapped[int | None]
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_audit_log_entity", "entity_type", "entity_id"),)


class ExtraClass(Base):
    """One extracurricular course. Only the main admin creates or edits these."""

    __tablename__ = "extra_classes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)
    # Per-locale overrides for `title` and `description`. Null is fine; the
    # values above become the primary language (usually English).
    i18n: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    category: Mapped[str | None] = mapped_column(String(80))
    teacher_name: Mapped[str] = mapped_column(String(120))
    # Gallery images shown on the club page (for example a WeChat QR code).
    images: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    capacity: Mapped[int | None]
    location: Mapped[str | None] = mapped_column(String(200))
    teacher_contact: Mapped[str | None] = mapped_column(String(200))
    age_min: Mapped[int | None]
    age_max: Mapped[int | None]
    status: Mapped[ClassStatus] = mapped_column(
        enum_column(ClassStatus, "class_status"),
        default=ClassStatus.DRAFT,
        index=True,
    )
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id])
    meetings: Mapped[list[ClassMeeting]] = relationship(
        back_populates="course",
        cascade="all, delete-orphan",
        order_by="(ClassMeeting.weekday, ClassMeeting.start_time)",
        lazy="selectin",
    )
    memberships: Mapped[list[ClassMembership]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_extra_classes_status_category", "status", "category"),
        Index("ix_extra_classes_title", "title"),
    )


class ClassMembership(Base):
    """One role per person per club: member, or visitor while waiting for a check.

    Visitors join themselves. Only staff promote a visitor to member. The unique
    constraint keeps a person from holding both roles in the same club.
    """

    __tablename__ = "class_memberships"

    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(
        ForeignKey("extra_classes.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[ClubRole] = mapped_column(
        enum_column(ClubRole, "club_role"), default=ClubRole.VISITOR
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    course: Mapped[ExtraClass] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(lazy="joined")

    __table_args__ = (
        UniqueConstraint("class_id", "user_id", name="uq_class_memberships_person"),
        Index("ix_class_memberships_user_role", "user_id", "role"),
    )


class ClassMeeting(Base):
    """A meeting slot: weekly recurring when ``date`` is null, one dated event otherwise."""

    __tablename__ = "class_meetings"

    id: Mapped[int] = mapped_column(primary_key=True)
    class_id: Mapped[int] = mapped_column(
        ForeignKey("extra_classes.id", ondelete="CASCADE"), index=True
    )
    weekday: Mapped[int]  # 0 = Monday ... 6 = Sunday
    # Concrete calendar date for one-off events; null means "every week".
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    room: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(Text)
    audience: Mapped[MeetingAudience] = mapped_column(
        enum_column(MeetingAudience, "meeting_audience"), default=MeetingAudience.EVERYONE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    course: Mapped[ExtraClass] = relationship(back_populates="meetings")
    signups: Mapped[list[MeetingSignup]] = relationship(
        back_populates="meeting", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("class_id", "date", "start_time", name="uq_class_meetings_dated"),
        Index("ix_class_meetings_weekday_time", "weekday", "start_time"),
    )


class MeetingSignup(Base):
    """A student marks that they plan to attend one dated event."""

    __tablename__ = "meeting_signups"

    id: Mapped[int] = mapped_column(primary_key=True)
    meeting_id: Mapped[int] = mapped_column(
        ForeignKey("class_meetings.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    meeting: Mapped[ClassMeeting] = relationship(back_populates="signups")
    user: Mapped[User] = relationship(lazy="joined")

    __table_args__ = (
        UniqueConstraint("meeting_id", "user_id", name="uq_meeting_signups_person"),
    )


class NewsPost(Base):
    """Campus or club news. Published as soon as staff post it, with no draft step."""

    __tablename__ = "news_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(Text)
    excerpt: Mapped[str | None] = mapped_column(String(320))
    image_url: Mapped[str | None] = mapped_column(String(500))
    # Per-locale overrides for `title`, `body`, `excerpt`. Null falls back to
    # the plain columns above (English primary).
    i18n: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    class_id: Mapped[int | None] = mapped_column(
        ForeignKey("extra_classes.id", ondelete="CASCADE"), index=True
    )
    audience: Mapped[NewsAudience] = mapped_column(
        enum_column(NewsAudience, "news_audience"), default=NewsAudience.PUBLIC
    )
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    course: Mapped[ExtraClass | None] = relationship(foreign_keys=[class_id])
    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class SiteSetting(Base):
    """Key/value settings the admin panel can change without a redeploy."""

    __tablename__ = "site_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(500), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MediaAsset(Base):
    """An uploaded image, stored in the database instead of on disk.

    Render's filesystem is ephemeral, so files written under ``static/uploads``
    are lost on every redeploy. Keeping the bytes here survives deploys and
    behaves the same on SQLite and Postgres. ``token`` is the unguessable part
    of the public URL and is stored verbatim, never derived from the filename.
    """

    __tablename__ = "media_assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    content_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    uploaded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
