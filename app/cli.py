"""Management commands.

Create the first main admin (superadmin) before anyone can approve admin requests::

    python -m app.cli create-superadmin --email boss@uni.edu --name "Main Admin"
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas, services
from app.db import SessionLocal
from app.models import ExtraClass, Role, User, UserStatus
from app.security import hash_password
from app.services import normalize_email

DEMO_FILE = Path(__file__).resolve().parent / "demo_clubs.json"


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
    """Create demo clubs from a JSON payload, skipping codes that already exist."""
    created_clubs = created_meetings = skipped = 0
    for item in data["clubs"]:
        payload = dict(item)
        slots = payload.pop("meetings", [])
        code = str(payload["code"]).strip().upper()
        if db.scalar(select(ExtraClass.id).where(ExtraClass.code == code)) is not None:
            skipped += 1
            continue

        course = services.create_class(
            db, owner, schemas.ClassCreate(owner_id=owner.id, **payload)
        )
        created_clubs += 1
        for slot in slots:
            services.create_meeting(
                db, course.id, owner, schemas.MeetingCreate(**slot)
            )
            created_meetings += 1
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

    seed = subparsers.add_parser("create-superadmin", help="Create the main admin account")
    seed.add_argument("--email", required=True)
    seed.add_argument("--name", required=True, dest="full_name")
    seed.add_argument("--password", help="Omit to be prompted securely")

    demo = subparsers.add_parser("seed-demo", help="Load demo clubs from a JSON file")
    demo.add_argument("--owner", required=True, help="Email of the admin who will own the clubs")
    demo.add_argument("--file", default=str(DEMO_FILE), help="Path to the demo JSON file")

    args = parser.parse_args(argv)
    if args.command == "create-superadmin":
        user = create_superadmin(args.email, args.full_name, args.password or _prompt_password())
        print(f"Superadmin created: {user.email} (id={user.id})")
    elif args.command == "seed-demo":
        clubs, meetings, skipped = seed_demo_file(Path(args.file), args.owner)
        print(
            f"Demo seed: {clubs} clubs and {meetings} meetings created; "
            f"{skipped} existing clubs skipped"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
