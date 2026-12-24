"""Management commands.

Create the first main admin (superadmin) before anyone can approve admin requests::

    python -m app.cli create-superadmin --email boss@uni.edu --name "Main Admin"

Seed the catalogue with realistic published classes, meetings and news before
the first visitors arrive (idempotent — safe to re-run)::

    python -m app.cli seed --admin-email boss@uni.edu --admin-password changeme-now
"""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
from datetime import time, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config, schemas, services, translation
from app.db import SessionLocal
from app.models import (
    ClassStatus,
    ExtraClass,
    MediaAsset,
    MeetingAudience,
    NewsAudience,
    NewsPost,
    Role,
    User,
    UserStatus,
)
from app.security import hash_password
from app.services import normalize_email


DEMO_FILE = Path(__file__).with_name("demo_clubs.json")


# --- Seed catalogue --------------------------------------------------------

SEED_CLASSES = [
    ("ROBOTICS", "Robotics Club", "Engineering", "Prof. Wei Chen", 30,
     "Build and program autonomous robots for campus competitions. Open to all skill levels.",
     [(0, time(18, 30), time(20, 0), "Lab A204")]),
    ("BADMINTON", "Badminton Club", "Sports", "Coach Lin", 40,
     "Weekly training and friendly matches for players from beginner to varsity level.",
     [(1, time(19, 0), time(21, 0), "Gymnasium"), (4, time(19, 0), time(21, 0), "Gymnasium")]),
    ("PHOTO", "Photography Club", "Arts", "Ms. Sarah Liu", 25,
     "Landscape, portrait and event photography with campus darkroom access.",
     [(2, time(18, 0), time(19, 30), "Arts Building 301")]),
    ("DEBATE", "Debate Society", "Humanities", "Dr. Alex Petrov", 20,
     "Inter-varsity parliamentary debate training; weekly topic and mock rounds.",
     [(3, time(19, 0), time(21, 0), "Hall B-12")]),
    ("CHESS", "Chess Club", "Sports", "Mr. Ivan Sokolov", 24,
     "Casual play, blitz tournaments and coaching from senior players.",
     [(5, time(16, 0), time(18, 0), "Student Center 2F")]),
    ("CALLIG", "Calligraphy & Brush Art", "Arts", "Ms. Jing Zhou", 20,
     "Chinese and modern calligraphy; materials provided for first sessions.",
     [(2, time(16, 0), time(17, 30), "Arts Building 105")]),
    ("BASKETBALL", "Basketball Club", "Sports", "Coach Wang", 50,
     "Men's and women's teams, open training and intramural league games.",
     [(4, time(17, 0), time(19, 0), "Outdoor Court 1"), (6, time(9, 0), time(11, 0), "Outdoor Court 1")]),
    ("AILAB", "AI & Coding Lab", "Engineering", "Prof. Maria Gonzalez", 35,
     "Hands-on workshops in Python, machine learning and building small AI projects.",
     [(1, time(18, 0), time(20, 0), "Lab C310")]),
    ("CHORUS", "Campus Chorus", "Arts", "Ms. Elena Park", 45,
     "All-voice choir preparing for the winter concert; sight-reading welcome.",
     [(3, time(18, 0), time(20, 0), "Music Hall")]),
    ("YOGA", "Yoga & Wellbeing", "Wellness", "Ms. Tina Huang", 30,
     "Vinyasa and restorative yoga to balance study stress; bring your own mat.",
     [(0, time(17, 30), time(18, 30), "Studio 1"), (2, time(17, 30), time(18, 30), "Studio 1")]),
    ("DRAMA", "Drama Troupe", "Arts", "Mr. Oscar Smith", 22,
     "Acting, improv and scene work culminating in a spring campus production.",
     [(5, time(18, 0), time(20, 30), "Theater Annex")]),
    ("VOLLEYBALL", "Volleyball Club", "Sports", "Coach Li", 36,
     "Recreational and competitive volleyball; beginners learn the basics in warm-up sessions.",
     [(4, time(17, 0), time(19, 0), "Gymnasium")]),
]

SEED_NEWS = [
    ("Clubs week kicks off on campus",
     "Browse the catalogue and join any club in two clicks during Clubs Week. Staff are at the info desk in the Student Center to help you get started.",
     "Clubs Week is here — join a club in two clicks."),
    ("Robotics Club takes 2nd place at city meet",
     "Congratulations to the Robotics Club on finishing second at this weekend's city competition. Their next meeting is open to new members.",
     "Our robotics team returns with a city-wide prize."),
    ("Winter concert tickets now open",
     "The Campus Chorus and Drama Troupe are performing together on December 18. Sign up for the chorus or drama troupe to take part, or watch the show from the audience.",
     "December 18: chorus and drama take the stage together."),
    ("New AI Lab workshop: build your first chatbot",
     "The AI & Coding Lab is running a beginner workshop this Tuesday. No prior experience needed — bring a laptop and leave with a working chatbot.",
     "Beginner AI workshop this Tuesday — laptop required, experience not."),
]


def _get_or_create_admin(email: str, password: str | None) -> User:
    normalized = normalize_email(email)
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == normalized))
        if existing is not None:
            if existing.role not in (Role.ADMIN, Role.SUPERADMIN):
                raise SystemExit(f"{email} exists but is not an admin/staff account")
            return existing
        if not password:
            raise SystemExit(
                f"No staff account for {email}. Run create-superadmin first, or pass --admin-password."
            )
        user = User(
            email=normalized,
            full_name="Seed Admin",
            password_hash=hash_password(password),
            role=Role.SUPERADMIN,
            status=UserStatus.ACTIVE,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def seed_catalogue(admin_email: str, admin_password: str | None) -> None:
    actor = _get_or_create_admin(admin_email, admin_password)

    with SessionLocal() as db:
        created_classes = 0
        for code, title, category, teacher, capacity, description, meetings in SEED_CLASSES:
            if db.scalar(select(ExtraClass.id).where(ExtraClass.code == code)) is not None:
                continue
            course = services.create_class(
                db, actor, schemas.ClassCreate(
                    code=code, title=title, description=description, category=category,
                    teacher_name=teacher, capacity=capacity, status=ClassStatus.PUBLISHED,
                )
            )
            for weekday, start, end, room in meetings:
                services.create_meeting(
                    db, course.id, actor, schemas.MeetingCreate(
                        weekday=weekday, start_time=start, end_time=end,
                        room=room, audience=MeetingAudience.EVERYONE,
                    )
                )
            created_classes += 1

        created_news = 0
        for title, body, excerpt in SEED_NEWS:
            if db.scalar(select(NewsPost.id).where(NewsPost.title == title)) is not None:
                continue
            services.create_news(
                db, actor, schemas.NewsCreate(
                    title=title, body=body, excerpt=excerpt,
                    audience=NewsAudience.PUBLIC,
                )
            )
            created_news += 1

    print(f"Seed complete: {created_classes} new classes, {created_news} new news posts.")
    print("(Items that already existed were skipped — the command is idempotent.)")


def create_superadmin(email: str, full_name: str, password: str) -> User:
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == normalize_email(email)))
        if existing is not None:
            raise SystemExit(f"An account with {email} already exists")

        user = User(
            email=normalize_email(email),
            full_name=full_name.strip(),
            password_hash=hash_password(password),
            role=Role.SUPERADMIN,
            status=UserStatus.ACTIVE,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def seed_demo(db: Session, data: dict, owner: User) -> tuple[int, int, int]:
    """Create demo clubs from a JSON payload, skipping titles that already exist."""
    created_clubs = created_meetings = skipped = 0
    for item in data["clubs"]:
        payload = dict(item)
        slots = payload.pop("meetings", [])
        title = str(payload.get("title", "")).strip()
        if db.scalar(select(ExtraClass.id).where(ExtraClass.title == title)) is not None:
            skipped += 1
            continue

        payload.setdefault(
            "location", (slots[0].get("room") if slots else None) or "Campus"
        )
        payload["meetings"] = slots
        services.create_class(
            db, owner, schemas.ClassCreate(owner_id=owner.id, **payload)
        )
        created_clubs += 1
        created_meetings += len(slots)
    return created_clubs, created_meetings, skipped


def seed_demo_file(file_path: Path, owner_email: str) -> tuple[int, int, int]:
    """Load a demo JSON file and attach every club to an existing admin."""
    with SessionLocal() as db:
        owner = db.scalar(
            select(User).where(User.email == normalize_email(owner_email))
        )
        if owner is None:
            raise SystemExit(
                f"No account with email {owner_email}. Create it or grant admin access first."
            )
        if owner.role not in (Role.ADMIN, Role.SUPERADMIN):
            raise SystemExit(f"{owner_email} is not an administrator")
        data = json.loads(file_path.read_text(encoding="utf-8"))
        return seed_demo(db, data, owner)


CATALOGUE_FIELDS = ("title", "description", "teacher_name", "location", "category")


def clean_catalog(hide_codes: list[str]) -> tuple[int, int, int]:
    """Collapse repeated whitespace, unpublish junk clubs and drop dead images."""
    normalised = hidden = images_cleared = 0
    with SessionLocal() as db:
        for course in db.scalars(select(ExtraClass)).all():
            changed = False
            for field in CATALOGUE_FIELDS:
                value = getattr(course, field)
                if not isinstance(value, str):
                    continue
                cleaned = re.sub(r"\s+", " ", value).strip()
                if cleaned != value:
                    setattr(course, field, cleaned)
                    changed = True
            if changed:
                normalised += 1

        for code in hide_codes:
            course = db.scalar(select(ExtraClass).where(ExtraClass.code == code))
            if course is not None and course.status != ClassStatus.DRAFT:
                course.status = ClassStatus.DRAFT
                hidden += 1

        for post in db.scalars(select(NewsPost)).all():
            if post.image_url and "text_to_image" in post.image_url:
                post.image_url = None
                images_cleared += 1

        db.commit()
    return normalised, hidden, images_cleared


def _missing_locales(obj: object, fields: tuple[str, ...]) -> bool:
    """Whether a record still lacks a language for text it actually has."""
    data = getattr(obj, "i18n", None) or {}
    for locale in translation.TARGET_LOCALES:
        entry = data.get(locale) or {}
        for field in fields:
            if getattr(obj, field, None) and not entry.get(field):
                return True
    return False


def translate_content() -> tuple[int, int, int]:
    """Translate existing news and clubs that lack Russian or Chinese text.

    Returns how many posts and clubs actually changed, plus how many records
    still miss a language (provider timeouts), so a re-run is an obvious next
    step. Records that already carry a translation of the current text are
    skipped, so the command is safe to run again and costs nothing for
    unchanged content.
    """
    posts_changed = 0
    clubs_changed = 0
    remaining = 0
    post_fields = ("title", "body", "excerpt")
    club_fields = ("title", "description")
    with SessionLocal() as db:
        posts = db.scalars(select(NewsPost)).all()
        clubs = db.scalars(select(ExtraClass)).all()
        print(f"Checking {len(posts)} news posts and {len(clubs)} clubs…", flush=True)
        for post in posts:
            if translation.translate_record(post, post_fields):
                posts_changed += 1
                print(f"  news {post.id}: filled missing locales", flush=True)
        for course in clubs:
            if translation.translate_record(course, club_fields):
                clubs_changed += 1
                print(f"  club {course.id}: filled missing locales", flush=True)
        db.commit()
        remaining = sum(
            1 for post in posts if _missing_locales(post, post_fields)
        ) + sum(1 for course in clubs if _missing_locales(course, club_fields))
    return posts_changed, clubs_changed, remaining


def prune_media(older_than_days: int = 7) -> int:
    """Delete stored images no news post points at any more.

    Uploads live in the database, so without this a replaced or removed cover
    still occupies storage forever. Young assets are kept because an editor may
    have uploaded an image before saving the post.
    """
    cutoff = services.utcnow() - timedelta(days=older_than_days)
    with SessionLocal() as db:
        referenced = {
            url.rsplit("/", 1)[-1]
            for url in db.scalars(
                select(NewsPost.image_url).where(NewsPost.image_url.is_not(None))
            )
            if url
        }
        stale = db.scalars(select(MediaAsset).where(MediaAsset.created_at < cutoff)).all()
        removed = 0
        for asset in stale:
            if asset.token in referenced:
                continue
            db.delete(asset)
            removed += 1
        db.commit()
    return removed


def _prompt_password() -> str:
    password = getpass.getpass("Password: ")
    if len(password) < 8:
        raise SystemExit("Password must be at least 8 characters")
    if password != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    return password


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Management commands")
    subparsers = parser.add_subparsers(dest="command", required=True)

    admin_parser = subparsers.add_parser("create-superadmin", help="Create the main admin account")
    admin_parser.add_argument("--email", required=True)
    admin_parser.add_argument("--name", required=True, dest="full_name")
    admin_parser.add_argument("--password", help="Omit to be prompted securely")

    seed_parser = subparsers.add_parser("seed", help="Seed the catalogue with demo classes and news")
    seed_parser.add_argument("--admin-email", required=True)
    seed_parser.add_argument("--admin-password", help="Create the admin if missing; omit to require an existing account")

    demo_parser = subparsers.add_parser("seed-demo", help="Load demo clubs from a JSON file")
    demo_parser.add_argument("--owner", required=True, help="Email of the admin who will own the clubs")
    demo_parser.add_argument("--file", default=str(DEMO_FILE), help="Path to the demo JSON file")

    clean_parser = subparsers.add_parser(
        "clean-catalog", help="Collapse repeated whitespace and unpublish junk clubs"
    )
    clean_parser.add_argument(
        "--hide-code",
        action="append",
        default=[],
        dest="hide_codes",
        metavar="CODE",
        help="Club code to unpublish; repeat the flag for several clubs",
    )

    prune_parser = subparsers.add_parser(
        "prune-media", help="Delete uploaded images no news post references"
    )
    prune_parser.add_argument(
        "--older-than-days",
        type=int,
        default=7,
        help="Keep assets younger than this many days (default: 7)",
    )

    subparsers.add_parser(
        "translate-content",
        help="Fill missing Russian and Chinese translations for existing news and clubs",
    )

    args = parser.parse_args(argv)
    if args.command == "create-superadmin":
        user = create_superadmin(args.email, args.full_name, args.password or _prompt_password())
        print(f"Superadmin created: {user.email} (id={user.id})")
    elif args.command == "seed":
        seed_catalogue(args.admin_email, args.admin_password)
    elif args.command == "seed-demo":
        clubs, meetings, skipped = seed_demo_file(Path(args.file), args.owner)
        print(
            f"Demo seed: {clubs} clubs and {meetings} meetings created; "
            f"{skipped} existing clubs skipped"
        )
    elif args.command == "clean-catalog":
        normalised, hidden, images_cleared = clean_catalog(args.hide_codes)
        print(
            f"Catalogue cleaned: {normalised} clubs normalised; "
            f"{hidden} clubs moved to draft; {images_cleared} dead news images removed"
        )
    elif args.command == "prune-media":
        removed = prune_media(args.older_than_days)
        print(f"Media pruned: {removed} unused images deleted")
    elif args.command == "translate-content":
        if not translation.enabled():
            print("Set ARK_API_KEY and ARK_MODEL first; nothing was translated")
            return 1
        print(f"Contacting Doubao ({config.ARK_MODEL})…", flush=True)
        try:
            translation.translate_fields({"probe": "Hello"}, "ru")
        except translation.TranslationError as error:
            print(f"Doubao is not reachable: {error}")
            print(
                "Check ARK_API_KEY, ARK_MODEL and ARK_BASE_URL; the key must belong "
                "to the same region as the base URL."
            )
            return 1
        posts, clubs, remaining = translate_content()
        print(f"Translated {posts} news posts and {clubs} clubs")
        if remaining:
            print(
                f"{remaining} records still miss a language (provider timeout). "
                "Run the command again to retry them."
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
