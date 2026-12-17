"""Class catalogue: public read, main-admin writes, staff-managed weekly slots."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import schemas, services
from app.api.deps import get_current_user, get_optional_user, require_roles
from app.db import get_db
from app.models import (
    ClassMeeting,
    ClassMembership,
    ClassStatus,
    ClubRole,
    ExtraClass,
    MeetingAudience,
    MeetingSignup,
    Role,
    User,
)

router = APIRouter(prefix="/classes", tags=["classes"])

STAFF_ROLES = (Role.ADMIN, Role.SUPERADMIN)

# Visitors (guest enrollments) expire after 7 days — they disappear from
# "my classes" and the roster; members stay indefinitely.
VISITOR_EXPIRY_DAYS = 7


def _is_visitor_expired(membership: ClassMembership) -> bool:
    """A visitor row older than VISITOR_EXPIRY_DAYS is treated as absent."""
    if membership.role != ClubRole.VISITOR:
        return False
    from datetime import datetime, timezone, timedelta
    age = datetime.now(timezone.utc) - membership.created_at.replace(tzinfo=timezone.utc)
    return age > timedelta(days=VISITOR_EXPIRY_DAYS)


def _drop_expired_visitors(db: Session) -> int:
    """One-shot hard-delete of all expired visitor rows. Returns count removed."""
    from datetime import datetime, timezone, timedelta
    cutoff = datetime.now(timezone.utc) - timedelta(days=VISITOR_EXPIRY_DAYS)
    n = db.query(ClassMembership).filter(
        ClassMembership.role == ClubRole.VISITOR,
        ClassMembership.created_at < cutoff.replace(tzinfo=None),
    ).delete(synchronize_session=False)
    db.commit()
    return n


def _is_staff(user: User | None) -> bool:
    return user is not None and user.role in STAFF_ROLES


def _load_creator_names(db: Session, course_ids: list[int]) -> dict[int, str]:
    """Map course.id -> creator full_name (for courses with created_by_id)."""
    if not course_ids:
        return {}
    # Build mapping: course.id -> creator full_name
    creator_ids = {
        cid for (cid,) in db.execute(
            select(ExtraClass.created_by_id).where(ExtraClass.id.in_(course_ids))
        ).all() if cid is not None
    }
    if not creator_ids:
        return {}
    users = db.scalars(select(User).where(User.id.in_(creator_ids))).all()
    return {u.id: u.full_name for u in users}


def _load_membership_counts(
    db: Session, course_ids: list[int]
) -> dict[int, dict[str, int]]:
    """Map course.id -> {"member": N, "visitor": M}. Expired visitors excluded."""
    if not course_ids:
        return {}
    from datetime import datetime, timezone, timedelta
    cutoff = datetime.now(timezone.utc) - timedelta(days=VISITOR_EXPIRY_DAYS)
    result: dict[int, dict[str, int]] = {cid: {"member": 0, "visitor": 0} for cid in course_ids}
    rows = db.execute(
        select(ClassMembership.class_id, ClassMembership.role, func.count())
        .where(ClassMembership.class_id.in_(course_ids))
        .where(
            (ClassMembership.role == ClubRole.MEMBER)
            | (ClassMembership.created_at >= cutoff.replace(tzinfo=None))
        )
        .group_by(ClassMembership.class_id, ClassMembership.role)
    ).all()
    for class_id, role, count in rows:
        key = "member" if role == ClubRole.MEMBER else "visitor"
        result[class_id][key] = count
    return result


def _member_class_ids(db: Session, user: User | None) -> set[int]:
    if user is None:
        return set()
    return set(
        db.scalars(
            select(ClassMembership.class_id).where(
                ClassMembership.user_id == user.id,
                ClassMembership.role == ClubRole.MEMBER,
            )
        ).all()
    )


def _roles_by_class(db: Session, user: User | None) -> dict[int, ClubRole]:
    """Map class_id -> the viewer's role, for classes they joined.
    Expired visitor rows are silently dropped — they count as "no role"."""
    if user is None:
        return {}
    rows = db.scalars(
        select(ClassMembership).where(ClassMembership.user_id == user.id)
    ).all()
    return {row.class_id: row.role for row in rows if not _is_visitor_expired(row)}


def _can_see_meeting(
    meeting: schemas.MeetingOut, user: User | None, member_class_ids: set[int]
) -> bool:
    if meeting.audience == MeetingAudience.EVERYONE:
        return True
    if user is None:
        return False
    if _is_staff(user):
        return True
    return meeting.class_id in member_class_ids


def _class_out(
    course: ExtraClass,
    user: User | None,
    member_class_ids: set[int],
    roles_by_class: dict[int, ClubRole] | None = None,
    creator_name: str | None = None,
    counts: dict[str, int] | None = None,
) -> schemas.ClassOut:
    payload = schemas.ClassOut.model_validate(course)
    payload.meetings = [
        meeting
        for meeting in payload.meetings
        if _can_see_meeting(meeting, user, member_class_ids)
    ]
    if roles_by_class is not None:
        payload.viewer_role = roles_by_class.get(course.id)
    if creator_name is not None:
        payload.created_by_name = creator_name
    if counts is not None:
        payload.member_count = counts.get("member", 0)
        payload.visitor_count = counts.get("visitor", 0)
    return payload


def _attach_signups(
    db: Session, payloads: list[schemas.ClassOut], user: User | None
) -> None:
    """Fill signup_count / viewer_signed_up for every visible meeting in one pass."""
    meeting_ids = [meeting.id for payload in payloads for meeting in payload.meetings]
    if not meeting_ids:
        return
    counts = dict(
        db.execute(
            select(MeetingSignup.meeting_id, func.count())
            .where(MeetingSignup.meeting_id.in_(meeting_ids))
            .group_by(MeetingSignup.meeting_id)
        ).all()
    )
    signed: set[int] = set()
    if user is not None:
        signed = set(
            db.scalars(
                select(MeetingSignup.meeting_id).where(
                    MeetingSignup.user_id == user.id,
                    MeetingSignup.meeting_id.in_(meeting_ids),
                )
            ).all()
        )
    for payload in payloads:
        for meeting in payload.meetings:
            meeting.signup_count = counts.get(meeting.id, 0)
            meeting.viewer_signed_up = meeting.id in signed


def _signup_count(db: Session, meeting_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(MeetingSignup)
            .where(MeetingSignup.meeting_id == meeting_id)
        )
        or 0
    )


@router.get("", response_model=schemas.ClassList)
def list_classes(
    q: str | None = Query(default=None, max_length=120, description="Code, title or teacher"),
    category: str | None = Query(default=None, max_length=80),
    status_filter: ClassStatus | None = Query(default=None, alias="status"),
    scope: str | None = Query(
        default=None,
        pattern="^(managed|all)$",
        description="managed returns only classes the caller may administer",
    ),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
) -> schemas.ClassList:
    stmt = select(ExtraClass)
    if _is_staff(user):
        if user.role != Role.SUPERADMIN:
            # Admins see the public catalogue plus the classes they own.
            stmt = stmt.where(
                or_(
                    ExtraClass.status == ClassStatus.PUBLISHED,
                    ExtraClass.created_by_id == user.id,
                )
            )
        if status_filter is not None:
            stmt = stmt.where(ExtraClass.status == status_filter)
    else:
        # Visitors and students only ever see the published catalogue.
        stmt = stmt.where(ExtraClass.status == ClassStatus.PUBLISHED)

    if scope == "managed":
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
            )
        if not _is_staff(user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail="Staff access required"
            )
        if user.role != Role.SUPERADMIN:
            stmt = stmt.where(ExtraClass.created_by_id == user.id)

    if q:
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                ExtraClass.code.ilike(pattern),
                ExtraClass.title.ilike(pattern),
                ExtraClass.teacher_name.ilike(pattern),
                ExtraClass.description.ilike(pattern),
            )
        )
    if category:
        stmt = stmt.where(ExtraClass.category == category.strip())

    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    classes = db.scalars(
        stmt.order_by(ExtraClass.created_at.desc()).limit(limit).offset(offset)
    ).all()
    member_class_ids = _member_class_ids(db, user)
    roles_by_class = _roles_by_class(db, user)
    course_ids = [c.id for c in classes]
    creator_names = _load_creator_names(db, course_ids)
    counts_map = _load_membership_counts(db, course_ids)
    items = [
        _class_out(
            course,
            user,
            member_class_ids,
            roles_by_class,
            creator_name=(creator_names.get(course.created_by_id) if course.created_by_id else None),
            counts=counts_map.get(course.id),
        )
        for course in classes
    ]
    _attach_signups(db, items, user)
    return schemas.ClassList(items=items, total=total)


@router.get("/created-by-me", response_model=schemas.ClassList)
def classes_created_by_me(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.ClassList:
    """All classes the signed-in admin/superadmin created. Accessible by staff only."""
    classes = db.scalars(
        select(ExtraClass)
        .where(ExtraClass.created_by_id == user.id)
        .order_by(ExtraClass.created_at.desc())
    ).all()
    member_class_ids = _member_class_ids(db, user)
    course_ids = [c.id for c in classes]
    counts_map = _load_membership_counts(db, course_ids)
    creator_names = _load_creator_names(db, course_ids)
    items = [
        _class_out(
            course,
            user,
            member_class_ids,
            creator_name=(creator_names.get(course.created_by_id) if course.created_by_id else None),
            counts=counts_map.get(course.id),
        )
        for course in classes
    ]
    _attach_signups(db, items, user)
    return schemas.ClassList(items=items, total=len(classes))


@router.post("/conflicts", response_model=schemas.ConflictOut)
def check_schedule_conflict(
    payload: schemas.ConflictCheck,
    db: Session = Depends(get_db),
) -> schemas.ConflictOut:
    """Check if another class has a meeting at the same weekday + start_time + room."""
    stmt = select(ClassMeeting, ExtraClass).join(
        ExtraClass, ClassMeeting.class_id == ExtraClass.id
    ).where(
        ClassMeeting.weekday == payload.weekday,
        ClassMeeting.start_time == payload.start_time,
    )
    if payload.room:
        stmt = stmt.where(ClassMeeting.room == payload.room)
    if payload.exclude_class_id is not None:
        stmt = stmt.where(ExtraClass.id != payload.exclude_class_id)

    rows = db.execute(stmt).all()
    conflicts: list[dict[str, object]] = []
    for meeting, course in rows:
        conflicts.append({
            "class_id": course.id,
            "class_title": course.title,
            "class_code": course.code,
            "meeting_id": meeting.id,
            "room": meeting.room,
        })
    return schemas.ConflictOut(has_conflict=bool(conflicts), conflicts=conflicts)


@router.get("/mine", response_model=schemas.ClassList)
def my_classes(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> schemas.ClassList:
    """All classes the signed-in person has joined, with weekly meetings.

    Visitors and members both see their schedule; meetings with audience=members
    are hidden from rows where the person is only a visitor.
    """
    memberships = db.scalars(
        select(ClassMembership)
        .where(ClassMembership.user_id == user.id)
        .order_by(ClassMembership.created_at)
    ).all()

    if not memberships:
        return schemas.ClassList(items=[], total=0)

    class_ids = [m.class_id for m in memberships]
    role_by_class = {m.class_id: m.role for m in memberships}

    classes = db.scalars(
        select(ExtraClass)
        .where(ExtraClass.id.in_(class_ids))
        .order_by(ExtraClass.created_at)
    ).all()

    items: list[schemas.ClassOut] = []
    for course in classes:
        payload = schemas.ClassOut.model_validate(course)
        payload.viewer_role = role_by_class.get(course.id)
        if role_by_class.get(course.id) == ClubRole.VISITOR:
            payload.meetings = [
                meeting
                for meeting in payload.meetings
                if meeting.audience != MeetingAudience.MEMBERS
            ]
        items.append(payload)

    _attach_signups(db, items, user)
    return schemas.ClassList(items=items, total=len(items))


@router.get("/{class_id}", response_model=schemas.ClassOut)
def get_class(
    class_id: int,
    db: Session = Depends(get_db),
    user: User | None = Depends(get_optional_user),
) -> schemas.ClassOut:
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
    if course.status != ClassStatus.PUBLISHED:
        allowed = user is not None and (
            user.role == Role.SUPERADMIN or course.created_by_id == user.id
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
            )
    payload = _class_out(course, user, _member_class_ids(db, user), _roles_by_class(db, user))
    _attach_signups(db, [payload], user)
    return payload


@router.post("", response_model=schemas.ClassOut, status_code=status.HTTP_201_CREATED)
def create_class(
    payload: schemas.ClassCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(Role.SUPERADMIN)),
) -> ExtraClass:
    try:
        return services.create_class(db, actor, payload)
    except services.ClassCodeExhausted as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except services.ClassCodeContention as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:
        # Unique constraint collision in a race — let the caller retry
        if "UNIQUE constraint failed" in str(exc) or "duplicate key" in str(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Could not assign a unique club code — please retry.",
            ) from exc
        raise


@router.patch("/{class_id}", response_model=schemas.ClassOut)
def update_class(
    class_id: int,
    payload: schemas.ClassUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(Role.SUPERADMIN)),
) -> ExtraClass:
    try:
        return services.update_class(db, class_id, actor, payload)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc


@router.post("/{class_id}/archive", response_model=schemas.ClassOut)
def archive_class(
    class_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(Role.SUPERADMIN)),
) -> ExtraClass:
    try:
        return services.archive_class(db, class_id, actor)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc


@router.delete("/{class_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_class(
    class_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> None:
    """Hard-delete a class. Only its creator (or a superadmin) may do it."""
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
    is_creator = course.created_by_id is not None and course.created_by_id == actor.id
    if not is_creator and actor.role != Role.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the creator or a superadmin can delete this class",
        )
    db.delete(course)
    db.commit()


@router.post(
    "/{class_id}/meetings",
    response_model=schemas.MeetingOut,
    status_code=status.HTTP_201_CREATED,
)
def create_meeting(
    class_id: int,
    payload: schemas.MeetingCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MeetingOut:
    try:
        return services.create_meeting(db, class_id, actor, payload)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MeetingSlotTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This class already has a slot starting at that time",
        ) from exc


@router.patch("/{class_id}/meetings/{meeting_id}", response_model=schemas.MeetingOut)
def update_meeting(
    class_id: int,
    meeting_id: int,
    payload: schemas.MeetingUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MeetingOut:
    try:
        return services.update_meeting(db, class_id, meeting_id, actor, payload)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MeetingNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found"
        ) from exc
    except services.MeetingSlotTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This class already has a slot starting at that time",
        ) from exc
    except services.InvalidMeetingTime as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="end_time must be later than start_time",
        ) from exc


@router.delete("/{class_id}/meetings/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_meeting(
    class_id: int,
    meeting_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> None:
    try:
        services.delete_meeting(db, class_id, meeting_id, actor)
    except services.MeetingNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found"
        ) from exc


@router.post(
    "/{class_id}/meetings/bulk",
    response_model=schemas.MeetingBulkOut,
    status_code=status.HTTP_201_CREATED,
)
def create_bulk_meetings(
    class_id: int,
    payload: schemas.MeetingBulkCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MeetingBulkOut:
    """Schedule many dated events across a range (weekly or every N weeks)."""
    try:
        created, skipped = services.create_bulk_meetings(db, class_id, actor, payload)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except (services.InvalidMeetingRange, services.InvalidMeetingTime) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Check the date range, weekdays and times",
        ) from exc
    return schemas.MeetingBulkOut(created=created, skipped=skipped)


@router.post(
    "/{class_id}/meetings/{meeting_id}/signup",
    response_model=schemas.SignupStateOut,
)
def signup_meeting(
    class_id: int,
    meeting_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> schemas.SignupStateOut:
    """A signed-in person marks that they plan to attend a dated event."""
    try:
        services.signup_meeting(db, class_id, meeting_id, user)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MeetingNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found"
        ) from exc
    except services.MeetingNotSignupable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only dated events accept sign-ups",
        ) from exc
    except services.MeetingSignupForbidden as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot sign up for this event",
        ) from exc
    return schemas.SignupStateOut(
        signed_up=True, signup_count=_signup_count(db, meeting_id)
    )


@router.delete(
    "/{class_id}/meetings/{meeting_id}/signup",
    response_model=schemas.SignupStateOut,
)
def cancel_meeting_signup(
    class_id: int,
    meeting_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> schemas.SignupStateOut:
    try:
        services.cancel_meeting_signup(db, class_id, meeting_id, user)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MeetingNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found"
        ) from exc
    except services.SignupNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="You are not signed up"
        ) from exc
    return schemas.SignupStateOut(
        signed_up=False, signup_count=_signup_count(db, meeting_id)
    )


@router.get(
    "/{class_id}/meetings/{meeting_id}/signups",
    response_model=schemas.MeetingSignupList,
)
def list_meeting_signups(
    class_id: int,
    meeting_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MeetingSignupList:
    """The club owner sees the list of people who signed up for an event."""
    try:
        signups = services.list_meeting_signups(db, class_id, meeting_id, actor)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MeetingNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found"
        ) from exc
    items = [
        schemas.MeetingSignupOut(
            id=signup.id,
            meeting_id=signup.meeting_id,
            user_id=signup.user_id,
            created_at=signup.created_at,
            full_name=signup.user.full_name if signup.user else "",
            email=signup.user.email if signup.user else "",
        )
        for signup in signups
    ]
    return schemas.MeetingSignupList(items=items, total=len(items))


@router.post(
    "/{class_id}/membership",
    response_model=schemas.MembershipOut,
    status_code=status.HTTP_201_CREATED,
)
def join_class(
    class_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> schemas.MembershipOut:
    """Anyone signed in may join a published club as a visitor."""
    try:
        return services.join_class(db, class_id, user)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.ClassNotJoinable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This class is not open for joining",
        ) from exc
    except services.MembershipExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a role in this class",
        ) from exc


@router.delete("/{class_id}/membership", status_code=status.HTTP_204_NO_CONTENT)
def leave_class(
    class_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    """A signed-in person leaves a class they previously joined."""
    try:
        services.leave_class(db, class_id, user)
    except services.MembershipNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="You are not in this class"
        ) from exc


@router.get("/{class_id}/memberships", response_model=schemas.MembershipList)
def list_memberships(
    class_id: int,
    role_filter: ClubRole | None = Query(default=None, alias="role"),
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MembershipList:
    course = db.get(ExtraClass, class_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Class not found")
    if actor.role != Role.SUPERADMIN and course.created_by_id != actor.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This class is managed by another administrator",
        )

    stmt = select(ClassMembership).where(ClassMembership.class_id == class_id)
    if role_filter is not None:
        stmt = stmt.where(ClassMembership.role == role_filter)
    memberships = db.scalars(stmt.order_by(ClassMembership.created_at)).all()
    return schemas.MembershipList(
        items=[schemas.MembershipOut.model_validate(item) for item in memberships],
        total=len(memberships),
    )


@router.patch("/{class_id}/memberships/{user_id}", response_model=schemas.MembershipOut)
def set_membership_role(
    class_id: int,
    user_id: int,
    payload: schemas.MembershipRoleUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> schemas.MembershipOut:
    """Staff promote a visitor to member, or move a member back to visitor."""
    try:
        return services.set_membership_role(db, class_id, user_id, actor, payload.role)
    except services.ClassNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Class not found"
        ) from exc
    except services.MembershipNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        ) from exc


@router.delete("/{class_id}/memberships/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_membership(
    class_id: int,
    user_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles(*STAFF_ROLES)),
) -> None:
    try:
        services.remove_membership(db, class_id, user_id, actor)
    except services.MembershipNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
        ) from exc
