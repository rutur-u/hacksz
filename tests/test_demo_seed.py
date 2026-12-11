"""Demo seed: loading club fixtures is idempotent and assigns the owner."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import cli
from app.models import ClassMeeting, ClassStatus, ExtraClass, User

DEMO = {
    "version": 1,
    "clubs": [
        {
            "code": "DEMO-CHESS",
            "title": "Demo Chess Club",
            "description": "Weekly games for all levels.",
            "category": "Games",
            "teacher_name": "Demo Teacher",
            "capacity": 12,
            "status": "published",
            "meetings": [
                {
                    "weekday": 2,
                    "start_time": "17:00:00",
                    "end_time": "19:00:00",
                    "room": "Room 1",
                    "audience": "everyone",
                },
                {
                    "weekday": 4,
                    "start_time": "18:00:00",
                    "end_time": "20:00:00",
                    "room": "Room 2",
                    "audience": "members",
                },
            ],
        }
    ],
}


def test_seed_demo_creates_clubs_and_is_idempotent(
    session_factory: sessionmaker[Session], admin_user: User
) -> None:
    with session_factory() as db:
        created, meetings, skipped = cli.seed_demo(db, DEMO, admin_user)
        assert (created, meetings, skipped) == (1, 2, 0)

    with session_factory() as db:
        course = db.scalar(select(ExtraClass))
        assert course is not None
        assert course.code.isdigit()
        assert course.created_by_id == admin_user.id
        assert len(db.scalars(select(ClassMeeting)).all()) == 2

        # Running the same payload again only skips existing clubs.
        created, meetings, skipped = cli.seed_demo(db, DEMO, admin_user)
        assert (created, meetings, skipped) == (0, 0, 1)


def test_clean_catalog_normalises_whitespace_and_hides_junk(
    session_factory: sessionmaker[Session], monkeypatch
) -> None:
    monkeypatch.setattr(cli, "SessionLocal", session_factory)
    with session_factory() as db:
        db.add(
            ExtraClass(
                code="231",
                title="Фке",
                teacher_name="Mikhail  Ivanov",
                status=ClassStatus.PUBLISHED,
            )
        )
        db.commit()

    normalised, hidden, cleared = cli.clean_catalog(["231"])

    assert (normalised, hidden) == (1, 1)
    assert cleared == 0
    with session_factory() as db:
        course = db.scalar(select(ExtraClass).where(ExtraClass.code == "231"))
        assert course is not None
        assert course.teacher_name == "Mikhail Ivanov"
        assert course.status == ClassStatus.DRAFT
