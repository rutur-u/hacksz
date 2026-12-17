"""Dated events, bulk schedules, RSVP sign-ups, club images and inline news images."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User

CLASS = {
    "title": "Robotics Club",
    "description": "Build small robots in a team.",
    "category": "Engineering",
    "teacher_name": "Dr Novak",
    "location": "Lab 3",
    "capacity": 20,
    "status": "published",
}

WEEKLY = {
    "weekday": 2,
    "start_time": "16:00:00",
    "end_time": "17:30:00",
    "room": "Lab 3",
}

DATED = {
    "date": "2027-03-10",
    "start_time": "18:00:00",
    "end_time": "20:00:00",
    "room": "Hall A",
}


def _create_class(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
    **overrides: object,
) -> dict[str, object]:
    login(superadmin.email, "rootpass123")
    response = client.post("/api/classes", json={**CLASS, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def test_bulk_schedule_creates_biweekly_dated_events(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
) -> None:
    course = _create_class(client, superadmin, login, owner_id=superadmin.id)
    url = f"/api/classes/{course['id']}/meetings/bulk"

    payload = {
        "start_date": "2027-03-01",
        "end_date": "2027-03-31",
        "weekdays": [0, 2],
        "start_time": "18:00:00",
        "end_time": "19:30:00",
        "interval_weeks": 2,
        "room": "Hall A",
    }
    created = client.post(url, json=payload)
    assert created.status_code == 201, created.text
    assert created.json()["created"] == 6
    assert created.json()["skipped"] == 0

    # Weeks 1, 3 and 5 of the range: Mondays Mar 1, 15, 29; Wednesdays Mar 3, 17, 31.
    detail = client.get(f"/api/classes/{course['id']}").json()
    dates = sorted(meeting["date"] for meeting in detail["meetings"])
    assert dates == ["2027-03-01", "2027-03-03", "2027-03-15", "2027-03-17", "2027-03-29", "2027-03-31"]
    by_date = {meeting["date"]: meeting for meeting in detail["meetings"]}
    assert by_date["2027-03-01"]["weekday"] == 0
    assert by_date["2027-03-03"]["weekday"] == 2

    # Running the same batch again skips the existing dates.
    again = client.post(url, json=payload)
    assert again.status_code == 201
    assert again.json() == {"created": 0, "skipped": 6}

    # Invalid ranges are rejected.
    bad = {**payload, "end_date": "2027-02-01"}
    assert client.post(url, json=bad).status_code == 422


def test_dated_event_single_create_and_edit(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
) -> None:
    course = _create_class(client, superadmin, login)
    url = f"/api/classes/{course['id']}/meetings"

    # Weekly slot still works.
    weekly = client.post(url, json=WEEKLY)
    assert weekly.status_code == 201
    assert weekly.json()["date"] is None

    # Dated event derives its weekday from the date (2027-03-10 is a Wednesday).
    dated = client.post(url, json=DATED)
    assert dated.status_code == 201, dated.text
    assert dated.json()["date"] == "2027-03-10"
    assert dated.json()["weekday"] == 2

    # The same date and start time clashes; a different start time is fine.
    assert client.post(url, json=DATED).status_code == 409
    second = client.post(url, json={**DATED, "start_time": "20:00:00", "end_time": "21:00:00"})
    assert second.status_code == 201

    # A weekly slot may reuse the same time as a dated event.
    weekly_other = {**WEEKLY, "weekday": 4, "start_time": "18:00:00", "end_time": "19:00:00"}
    assert client.post(url, json=weekly_other).status_code == 201

    meeting_id = dated.json()["id"]
    moved = client.patch(f"{url}/{meeting_id}", json={"date": "2027-03-12"})
    assert moved.status_code == 200
    assert moved.json()["date"] == "2027-03-12"
    assert moved.json()["weekday"] == 4


def test_event_signup_toggle_and_my_events(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
    register: Callable[..., dict[str, object]],
) -> None:
    course = _create_class(client, superadmin, login)
    url = f"/api/classes/{course['id']}/meetings"
    dated = client.post(url, json=DATED).json()
    weekly = client.post(url, json=WEEKLY).json()

    register(email="anna@uni.edu", full_name="Anna Lee")
    login("anna@uni.edu", "secret123")

    # Weekly slots also accept sign-ups and show up in "My events".
    weekly_signup = client.post(f"{url}/{weekly['id']}/signup")
    assert weekly_signup.status_code == 200, weekly_signup.text
    assert weekly_signup.json() == {"signed_up": True, "signup_count": 1}
    weekly_events = client.get("/api/me/events").json()["items"]
    assert len(weekly_events) == 1
    assert weekly_events[0]["meeting_id"] == weekly["id"]
    assert weekly_events[0]["date"] is None
    assert weekly_events[0]["weekday"] == 2
    assert client.delete(f"{url}/{weekly['id']}/signup").status_code == 200
    assert client.get("/api/me/events").json()["total"] == 0

    detail = client.get(f"/api/classes/{course['id']}").json()
    event = next(m for m in detail["meetings"] if m["id"] == dated["id"])
    assert event["signup_count"] == 0
    assert event["viewer_signed_up"] is False

    signed = client.post(f"{url}/{dated['id']}/signup")
    assert signed.status_code == 200, signed.text
    assert signed.json() == {"signed_up": True, "signup_count": 1}

    # Signing up twice is idempotent.
    again = client.post(f"{url}/{dated['id']}/signup")
    assert again.status_code == 200
    assert again.json() == {"signed_up": True, "signup_count": 1}

    detail = client.get(f"/api/classes/{course['id']}").json()
    event = next(m for m in detail["meetings"] if m["id"] == dated["id"])
    assert event["signup_count"] == 1
    assert event["viewer_signed_up"] is True

    events = client.get("/api/me/events")
    assert events.status_code == 200
    items = events.json()["items"]
    assert len(items) == 1
    assert items[0]["meeting_id"] == dated["id"]
    assert items[0]["class_title"] == "Robotics Club"
    assert items[0]["date"] == "2027-03-10"
    assert items[0]["is_past"] is False

    # The club owner sees the list of registered people.
    login(superadmin.email, "rootpass123")
    signups = client.get(f"{url}/{dated['id']}/signups")
    assert signups.status_code == 200, signups.text
    assert signups.json()["total"] == 1
    assert signups.json()["items"][0]["email"] == "anna@uni.edu"
    assert signups.json()["items"][0]["full_name"] == "Anna Lee"

    # Students cannot read the sign-up list.
    login("anna@uni.edu", "secret123")
    assert client.get(f"{url}/{dated['id']}/signups").status_code == 403

    cancelled = client.delete(f"{url}/{dated['id']}/signup")
    assert cancelled.status_code == 200
    assert cancelled.json() == {"signed_up": False, "signup_count": 0}
    assert client.delete(f"{url}/{dated['id']}/signup").status_code == 404
    assert client.get("/api/me/events").json()["total"] == 0

    client.cookies.clear()
    assert client.get("/api/me/events").status_code == 401


def test_members_only_event_requires_membership_to_sign_up(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
    register: Callable[..., dict[str, object]],
) -> None:
    course = _create_class(client, superadmin, login)
    url = f"/api/classes/{course['id']}/meetings"
    dated = client.post(url, json={**DATED, "audience": "members"}).json()

    register(email="bob@uni.edu", full_name="Bob Stone")
    login("bob@uni.edu", "secret123")
    denied = client.post(f"{url}/{dated['id']}/signup")
    assert denied.status_code == 403

    # Join as a visitor, then the owner promotes Bob to member.
    assert client.post(f"/api/classes/{course['id']}/membership").status_code == 201
    assert client.post(f"{url}/{dated['id']}/signup").status_code == 403

    login(superadmin.email, "rootpass123")
    promoted = client.patch(
        f"/api/classes/{course['id']}/memberships/{_user_id(client, 'bob@uni.edu')}",
        json={"role": "member"},
    )
    assert promoted.status_code == 200

    login("bob@uni.edu", "secret123")
    allowed = client.post(f"{url}/{dated['id']}/signup")
    assert allowed.status_code == 200
    assert allowed.json()["signup_count"] == 1


def test_teacher_owner_sees_named_signup_list(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
    register: Callable[..., dict[str, object]],
) -> None:
    course = _create_class(client, superadmin, login, owner_id=admin_user.id)
    url = f"/api/classes/{course['id']}/meetings"
    dated = client.post(url, json=DATED).json()

    register(email="anna@uni.edu", full_name="Anna Lee")
    login("anna@uni.edu", "secret123")
    assert client.post(f"{url}/{dated['id']}/signup").status_code == 200

    # The teacher assigned to the club sees the named list of registered people.
    login(admin_user.email, "staffpass123")
    signups = client.get(f"{url}/{dated['id']}/signups")
    assert signups.status_code == 200, signups.text
    assert signups.json()["total"] == 1
    assert signups.json()["items"][0]["full_name"] == "Anna Lee"
    assert signups.json()["items"][0]["email"] == "anna@uni.edu"

    # Weekly slots expose the same named list to the teacher.
    weekly = client.post(url, json=WEEKLY).json()
    login("anna@uni.edu", "secret123")
    assert client.post(f"{url}/{weekly['id']}/signup").status_code == 200
    login(admin_user.email, "staffpass123")
    weekly_signups = client.get(f"{url}/{weekly['id']}/signups")
    assert weekly_signups.status_code == 200
    assert weekly_signups.json()["total"] == 1
    assert weekly_signups.json()["items"][0]["email"] == "anna@uni.edu"

    # A different teacher without ownership cannot read it.
    foreign = _create_class(client, superadmin, login)
    foreign_url = f"/api/classes/{foreign['id']}/meetings"
    foreign_dated = client.post(foreign_url, json=DATED).json()
    login(admin_user.email, "staffpass123")
    assert client.get(f"{foreign_url}/{foreign_dated['id']}/signups").status_code == 403


def _user_id(client: TestClient, email: str) -> int:
    login_needed = client.post(
        "/api/auth/login", json={"identifier": "root@uni.edu", "password": "rootpass123"}
    )
    assert login_needed.status_code == 200
    for student in client.get("/api/students", params={"q": email}).json()["items"]:
        if student["email"] == email:
            return int(student["id"])
    raise AssertionError(f"student {email} not found")


def test_club_images_are_validated_and_stored(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
) -> None:
    course = _create_class(
        client,
        superadmin,
        login,
        images=["/media/qr-code", "https://example.com/photo.jpg", "/media/qr-code"],
    )
    assert course["images"] == ["/media/qr-code", "https://example.com/photo.jpg"]

    bad = client.post(
        "/api/classes",
        json={**CLASS, "title": "Bad Images", "images": ["javascript:alert(1)"]},
    )
    assert bad.status_code == 422
    assert client.post(
        "/api/classes", json={**CLASS, "title": "Protocol", "images": ["//evil.example"]}
    ).status_code == 422

    patched = client.patch(
        f"/api/classes/{course['id']}",
        json={"images": ["https://example.com/new.png"]},
    )
    assert patched.status_code == 200
    assert patched.json()["images"] == ["https://example.com/new.png"]

    cleared = client.patch(f"/api/classes/{course['id']}", json={"images": []})
    assert cleared.status_code == 200
    assert cleared.json()["images"] is None


def test_news_inline_image_tokens_are_validated(
    client: TestClient,
    superadmin: User,
    login: Callable[[str, str], None],
) -> None:
    login(superadmin.email, "rootpass123")
    good = client.post(
        "/api/news",
        json={
            "title": "Photo report",
            "body": "First paragraph.\n![QR code](/media/qr)\nMore text here.",
        },
    )
    assert good.status_code == 201, good.text
    assert "![QR code](/media/qr)" in good.json()["body"]

    bad = client.post(
        "/api/news",
        json={"title": "Bad link", "body": "Look ![x](javascript:alert(1)) here."},
    )
    assert bad.status_code == 422

    bad_patch = client.patch(
        f"/api/news/{good.json()['id']}",
        json={"body": "Look ![x](data:image/png;base64,abc) here."},
    )
    assert bad_patch.status_code == 422
