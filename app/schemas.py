"""Request and response models for the JSON API."""

from __future__ import annotations

import re
from datetime import date as date_cls
from datetime import datetime, time, timezone
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from app.models import (
    ApplicationStatus,
    ClassStatus,
    ClubRole,
    MeetingAudience,
    NewsAudience,
    Role,
    UserStatus,
)


class ORMModel(BaseModel):
    """Base for all API response models.

    All ``datetime`` values from the ORM are stored as naive UTC in SQLite.
    The field serialisers below make sure every outgoing timestamp carries a
    UTC ``Z`` suffix so browsers parse them as UTC rather than local time
    (which would otherwise skew "X minutes ago" computations by the TZ
    offset).
    """

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*")
    @classmethod
    def _utc_datetime_serializer(cls, value):
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        return value


class RegisterRequest(BaseModel):
    username: str | None = Field(
        default=None, min_length=3, max_length=60, pattern=r"^[A-Za-z0-9_][A-Za-z0-9_-]*$"
    )
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    student_number: str | None = Field(default=None, max_length=32)
    faculty: str | None = Field(default=None, max_length=120)
    study_year: int | None = Field(default=None, ge=1, le=8)
    phone: str | None = Field(default=None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def _name_is_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("full_name must contain at least 2 visible characters")
        return cleaned


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class EmailRequest(BaseModel):
    """Ask for a message: the confirmation code, or a password-reset link."""

    email: EmailStr


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class MessageOut(BaseModel):
    """Neutral confirmation: the answer must not reveal whether an account exists."""

    detail: str


class StudentProfileOut(ORMModel):
    student_number: str | None
    faculty: str | None
    study_year: int | None
    phone: str | None


class AdminProfileOut(ORMModel):
    position: str
    department: str | None
    approved_by_id: int | None
    approved_at: datetime
    note: str | None


class UserOut(ORMModel):
    id: int
    email: str
    username: str | None = None
    full_name: str
    role: Role
    status: UserStatus
    created_at: datetime
    last_login_at: datetime | None


class MeOut(BaseModel):
    user: UserOut
    student_profile: StudentProfileOut | None = None
    admin_profile: AdminProfileOut | None = None


class StudentOut(BaseModel):
    id: int
    email: str
    username: str | None = None
    full_name: str
    status: UserStatus
    created_at: datetime
    profile: StudentProfileOut | None = None


class PasswordResetOut(BaseModel):
    """The one-time password an administrator hands to the account holder."""

    password: str


class StudentList(BaseModel):
    items: list[StudentOut]
    total: int


class AdminOut(BaseModel):
    id: int
    email: str
    username: str | None = None
    full_name: str
    role: Role
    status: UserStatus
    created_at: datetime
    profile: AdminProfileOut | None = None


class AdminList(BaseModel):
    items: list[AdminOut]
    total: int


class AdminApplicationCreate(BaseModel):
    requested_position: str = Field(min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    motivation: str = Field(min_length=10, max_length=2000)


class DecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class AdminApplicationOut(ORMModel):
    id: int
    user_id: int
    requested_position: str
    department: str | None
    motivation: str
    status: ApplicationStatus
    reviewed_by_id: int | None
    reviewed_at: datetime | None
    decision_note: str | None
    created_at: datetime
    applicant: UserOut


class AdminApplicationList(BaseModel):
    items: list[AdminApplicationOut]
    total: int


class AdminGrantRequest(BaseModel):
    """The main admin promotes someone directly, without an application."""

    user_id: int = Field(ge=1)
    position: str = Field(default="Administrator", min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=120)


class AdminRevokeOut(BaseModel):
    """Result of taking the admin role back from a staff account."""

    user_id: int
    role: Role
    reassigned_clubs: int = 0


class MeetingCreate(BaseModel):
    weekday: int | None = Field(
        default=None, ge=0, le=6, description="0 = Monday, 6 = Sunday; derived from date when set"
    )
    date: date_cls | None = Field(
        default=None, description="Set for a one-off dated event; omit for a weekly slot"
    )
    start_time: time
    end_time: time
    room: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)
    audience: MeetingAudience = MeetingAudience.EVERYONE

    @model_validator(mode="after")
    def _normalise(self) -> MeetingCreate:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time")
        if self.date is not None:
            self.weekday = self.date.weekday()
        if self.weekday is None:
            raise ValueError("weekday or date is required")
        return self


class MeetingUpdate(BaseModel):
    weekday: int | None = Field(default=None, ge=0, le=6)
    date: date_cls | None = None
    start_time: time | None = None
    end_time: time | None = None
    room: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)
    audience: MeetingAudience | None = None


class MeetingBulkCreate(BaseModel):
    """Create dated events across a date range, e.g. biweekly through a semester."""

    start_date: date_cls
    end_date: date_cls
    weekdays: list[int] = Field(min_length=1, max_length=7)
    start_time: time
    end_time: time
    interval_weeks: int = Field(default=1, ge=1, le=8)
    room: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=500)
    audience: MeetingAudience = MeetingAudience.EVERYONE

    @model_validator(mode="after")
    def _validate_range(self) -> MeetingBulkCreate:
        if self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time")
        if self.end_date < self.start_date:
            raise ValueError("end_date must not be earlier than start_date")
        if (self.end_date - self.start_date).days > 400:
            raise ValueError("The date range must not exceed 400 days")
        if any(day < 0 or day > 6 for day in self.weekdays):
            raise ValueError("weekdays must be between 0 and 6")
        self.weekdays = sorted(set(self.weekdays))
        return self


class MeetingBulkOut(BaseModel):
    created: int
    skipped: int


class MeetingOut(ORMModel):
    id: int
    class_id: int
    weekday: int
    date: date_cls | None = None
    start_time: time
    end_time: time
    room: str | None
    note: str | None
    audience: MeetingAudience
    signup_count: int = 0
    viewer_signed_up: bool = False


class SignupStateOut(BaseModel):
    signed_up: bool
    signup_count: int


class MeetingSignupOut(ORMModel):
    id: int
    meeting_id: int
    user_id: int
    created_at: datetime
    full_name: str
    email: str


class MeetingSignupList(BaseModel):
    items: list[MeetingSignupOut]
    total: int


class MyEventOut(BaseModel):
    meeting_id: int
    class_id: int
    class_title: str
    date: date_cls | None = None
    weekday: int
    start_time: time
    end_time: time
    room: str | None
    note: str | None
    audience: MeetingAudience
    signed_up_at: datetime
    is_past: bool


class MyEventList(BaseModel):
    items: list[MyEventOut]
    total: int


class MeetingSeed(BaseModel):
    """Convenience type: the create_class endpoint accepts meetings inline."""
    weekday: int = Field(ge=0, le=6)
    start_time: time
    end_time: time | None = None
    room: str | None = Field(default=None, max_length=200)
    audience: MeetingAudience = MeetingAudience.EVERYONE

    @model_validator(mode="after")
    def _end_after_start(self) -> MeetingSeed:
        if self.end_time is not None and self.end_time <= self.start_time:
            raise ValueError("end_time must be later than start_time")
        return self


class ClassCreate(BaseModel):
    # NOTE: code is ignored server-side — automatically assigned as 0001…000N.
    # Optional here so clients don't have to send it; any value sent is discarded.
    code: str | None = Field(
        default=None,
        max_length=32,
        description="Ignored — auto-generated by the server.",
    )
    title: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=80)
    teacher_name: str = Field(min_length=2, max_length=120)
    teacher_contact: str | None = Field(default=None, max_length=200)
    capacity: int | None = Field(default=None, ge=1, le=1000)
    location: str = Field(min_length=1, max_length=200)
    age_min: int | None = Field(default=None, ge=0, le=100)
    age_max: int | None = Field(default=None, ge=0, le=100)
    status: ClassStatus = ClassStatus.DRAFT
    images: list[str] | None = None
    meetings: list[MeetingSeed] = Field(default_factory=list)
    i18n: dict[str, dict[str, str]] | None = None
    owner_id: int | None = Field(
        default=None,
        description="Staff account that manages this class; omit to leave it unassigned",
    )

    @model_validator(mode="after")
    def _age_range(self) -> ClassCreate:
        if self.age_min is not None and self.age_max is not None and self.age_min > self.age_max:
            raise ValueError("age_min must be <= age_max")
        return self

    @field_validator("location")
    @classmethod
    def _location_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Location is required")
        return stripped

    @field_validator("images")
    @classmethod
    def _validate_images(cls, value: list[str] | None) -> list[str] | None:
        return clean_image_urls(value)


def clean_image_urls(value: list[str] | None) -> list[str] | None:
    """Normalise club gallery URLs: absolute http(s) or a local /media path."""
    if value is None:
        return None
    cleaned: list[str] = []
    for raw in value:
        url = raw.strip()
        if not url:
            continue
        if not (
            url.startswith("http://")
            or url.startswith("https://")
            or (url.startswith("/") and not url.startswith("//"))
        ):
            raise ValueError("Each image must be an absolute URL or begin with /")
        if url not in cleaned:
            cleaned.append(url)
    if len(cleaned) > 12:
        raise ValueError("A club can have at most 12 images")
    return cleaned or None


class ClassUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=80)
    teacher_name: str | None = Field(default=None, min_length=2, max_length=120)
    teacher_contact: str | None = Field(default=None, max_length=200)
    capacity: int | None = Field(default=None, ge=1, le=1000)
    location: str | None = Field(default=None, max_length=200)
    age_min: int | None = Field(default=None, ge=0, le=100)
    age_max: int | None = Field(default=None, ge=0, le=100)
    status: ClassStatus | None = None
    images: list[str] | None = None
    i18n: dict[str, dict[str, str]] | None = None
    owner_id: int | None = None

    @field_validator("location")
    @classmethod
    def _location_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Location is required")
        return stripped

    @field_validator("images")
    @classmethod
    def _validate_images(cls, value: list[str] | None) -> list[str] | None:
        return clean_image_urls(value)


class ClassOut(ORMModel):
    id: int
    code: str
    title: str
    description: str | None
    category: str | None
    teacher_name: str
    teacher_contact: str | None
    capacity: int | None
    location: str | None
    age_min: int | None
    age_max: int | None
    status: ClassStatus
    images: list[str] | None = None
    created_by_id: int | None
    created_by_name: str | None = None
    member_count: int = 0
    visitor_count: int = 0
    created_at: datetime
    updated_at: datetime
    meetings: list[MeetingOut]
    i18n: dict[str, dict[str, str]] | None = None
    viewer_role: ClubRole | None = None


class ConflictCheck(BaseModel):
    weekday: int = Field(ge=0, le=6)
    start_time: time
    room: str | None = Field(default=None, max_length=200)
    exclude_class_id: int | None = None


class ConflictOut(BaseModel):
    has_conflict: bool
    conflicts: list[dict[str, object]] = []


class ClassList(BaseModel):
    items: list[ClassOut]
    total: int


class MembershipRoleUpdate(BaseModel):
    role: ClubRole


class MembershipOut(ORMModel):
    id: int
    class_id: int
    user_id: int
    role: ClubRole
    created_at: datetime
    updated_at: datetime
    user: UserOut


class MembershipList(BaseModel):
    items: list[MembershipOut]
    total: int


_INLINE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def validate_body_images(body: str) -> str:
    """Inline news images use ![alt](url); only http(s) or local / URLs are allowed."""
    for match in _INLINE_IMAGE_RE.finditer(body):
        url = match.group(1)
        if not (
            url.startswith("http://")
            or url.startswith("https://")
            or (url.startswith("/") and not url.startswith("//"))
        ):
            raise ValueError("Inline image URLs must be absolute or begin with /")
    return body


class NewsCreate(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    body: str = Field(min_length=10, max_length=20000)
    excerpt: str | None = Field(default=None, max_length=320)
    image_url: str | None = Field(default=None, max_length=500)
    class_id: int | None = Field(default=None, ge=1)
    audience: NewsAudience = NewsAudience.PUBLIC
    pinned: bool = False
    # Optional per-locale overrides
    i18n: dict[str, dict[str, str]] | None = None

    @model_validator(mode="after")
    def _members_news_needs_a_club(self) -> NewsCreate:
        if self.audience == NewsAudience.MEMBERS and self.class_id is None:
            raise ValueError("class_id is required for members-only news")
        return self

    @field_validator("body")
    @classmethod
    def _check_inline_images(cls, value: str) -> str:
        return validate_body_images(value)

    @field_validator("image_url")
    @classmethod
    def _validate_image_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if value and not (value.startswith("http://") or value.startswith("https://") or value.startswith("/")):
            raise ValueError("image_url must be an absolute URL or begin with /")
        return value or None


class NewsUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=160)
    body: str | None = Field(default=None, min_length=10, max_length=20000)
    excerpt: str | None = Field(default=None, max_length=320)
    image_url: str | None = Field(default=None, max_length=500)
    class_id: int | None = Field(default=None, ge=1)
    audience: NewsAudience | None = None
    pinned: bool | None = None
    i18n: dict[str, dict[str, str]] | None = None

    @field_validator("body")
    @classmethod
    def _check_inline_images(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_body_images(value)


class NewsOut(ORMModel):
    id: int
    title: str
    body: str
    excerpt: str | None
    image_url: str | None
    class_id: int | None
    audience: NewsAudience
    author_id: int | None
    pinned: bool
    published_at: datetime
    created_at: datetime
    updated_at: datetime
    i18n: dict[str, dict[str, str]] | None = None


class NewsList(BaseModel):
    items: list[NewsOut]
    total: int


class GoatCounterSettings(BaseModel):
    """GoatCounter site code: the subdomain part only, empty disables analytics."""

    goatcounter_code: str = Field(default="", max_length=60)

    @field_validator("goatcounter_code")
    @classmethod
    def _validate_code(cls, value: str) -> str:
        value = value.strip().lower()
        if not value:
            return ""
        allowed = all(ch.isalnum() and ch.isascii() or ch == "-" for ch in value)
        if not allowed or value.startswith("-") or value.endswith("-"):
            raise ValueError("use lowercase letters, digits and dashes only")
        return value


class SupportTurn(BaseModel):
    """One earlier chat message, replayed so follow-up questions stay coherent."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class SupportChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    history: list[SupportTurn] = Field(default_factory=list, max_length=8)
    locale: str | None = Field(default=None, max_length=8)

    @field_validator("message")
    @classmethod
    def _message_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank")
        return stripped


class SupportChatResponse(BaseModel):
    reply: str
