"""The main admin grants the admin role directly, without an application."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User


def test_main_admin_grants_admin_role(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
) -> None:
    student = register(email="bob@uni.edu", password="secret123", full_name="Bob Stone")

    login(superadmin.email, "rootpass123")
    granted = client.post(
        "/api/admins/grant",
        json={"user_id": student["id"], "position": "Events admin", "department": "Student life"},
    )
    assert granted.status_code == 201, granted.text
    assert granted.json()["role"] == "admin"
    assert granted.json()["profile"]["position"] == "Events admin"
    assert granted.json()["profile"]["approved_by_id"] == superadmin.id

    # The person now has an admin profile and can post news.
    login("bob@uni.edu", "secret123")
    me = client.get("/api/auth/me").json()
    assert me["user"]["role"] == "admin"
    assert me["admin_profile"]["position"] == "Events admin"
    assert client.post(
        "/api/news",
        json={"title": "First post", "body": "Written by the new events admin."},
    ).status_code == 201

    # Granting twice, or to a superadmin, is a conflict.
    login(superadmin.email, "rootpass123")
    assert client.post("/api/admins/grant", json={"user_id": student["id"]}).status_code == 409
    assert client.post("/api/admins/grant", json={"user_id": superadmin.id}).status_code == 409
    assert client.post("/api/admins/grant", json={"user_id": 999}).status_code == 404


def test_main_admin_revokes_admin_role(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
) -> None:
    student = register(email="bob@uni.edu", password="secret123", full_name="Bob Stone")
    login(superadmin.email, "rootpass123")
    assert client.post(
        "/api/admins/grant",
        json={"user_id": student["id"], "position": "Events admin"},
    ).status_code == 201
    course = client.post(
        "/api/classes",
        json={
            "title": "Robotics",
            "teacher_name": "Bob Stone",
            "location": "Room 1",
            "owner_id": student["id"],
            "meetings": [{"weekday": 1, "start_time": "16:00:00", "end_time": "17:00:00"}],
        },
    )
    assert course.status_code == 201, course.text
    course_id = course.json()["id"]

    # The new admin has a live session before the role is taken back.
    login("bob@uni.edu", "secret123")
    assert client.get("/api/auth/me").status_code == 200
    student_cookie = client.cookies.get("ec_session")
    assert student_cookie

    login(superadmin.email, "rootpass123")
    revoked = client.post(f"/api/admins/{student['id']}/revoke")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json() == {
        "user_id": student["id"],
        "role": "student",
        "reassigned_clubs": 1,
    }

    # Clubs owned by the revoked admin move to the main admin.
    moved = client.get(f"/api/classes/{course_id}").json()
    assert moved["created_by_id"] == superadmin.id

    # The old admin session is revoked immediately.
    client.cookies.set("ec_session", student_cookie)
    assert client.get("/api/auth/me").status_code == 401

    # A fresh login works as a plain student without an admin profile.
    client.cookies.clear()
    login("bob@uni.edu", "secret123")
    me = client.get("/api/auth/me").json()
    assert me["user"]["role"] == "student"
    assert me["admin_profile"] is None
    assert client.get("/api/admin-applications").status_code == 403
    assert client.post(
        "/api/news",
        json={"title": "Not allowed", "body": "Students cannot publish campus news."},
    ).status_code == 403


def test_revoke_rejects_invalid_targets_and_non_main_admins(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
    admin_user: User,
) -> None:
    student = register(email="bob@uni.edu")

    assert client.post(f"/api/admins/{admin_user.id}/revoke").status_code == 401

    login("bob@uni.edu", "secret123")
    assert client.post(f"/api/admins/{admin_user.id}/revoke").status_code == 403

    login(admin_user.email, "staffpass123")
    assert client.post(f"/api/admins/{superadmin.id}/revoke").status_code == 403

    login(superadmin.email, "rootpass123")
    assert client.post(f"/api/admins/{superadmin.id}/revoke").status_code == 409
    assert client.post(f"/api/admins/{student['id']}/revoke").status_code == 409
    assert client.post("/api/admins/999/revoke").status_code == 404


def test_only_main_admin_can_grant(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    admin_user: User,
) -> None:
    student = register(email="bob@uni.edu")

    assert client.post("/api/admins/grant", json={"user_id": student["id"]}).status_code == 401

    login("bob@uni.edu", "secret123")
    assert client.post("/api/admins/grant", json={"user_id": student["id"]}).status_code == 403

    login(admin_user.email, "staffpass123")
    assert client.post("/api/admins/grant", json={"user_id": student["id"]}).status_code == 403
