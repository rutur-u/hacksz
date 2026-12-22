"""Registration, login and access-control tests for the account API."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User


def test_register_creates_student_with_profile(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    body = register(
        email="  Anna.Lee@Uni.EDU ",
        full_name="Anna Lee",
        student_number="202600123",
        faculty="Engineering",
        study_year=2,
    )

    assert body["email"] == "anna.lee@uni.edu"
    assert body["role"] == "student"
    assert body["status"] == "active"
    assert "password" not in body
    assert "password_hash" not in body


def test_register_rejects_duplicate_email(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    register(email="anna@uni.edu")

    response = client.post(
        "/api/auth/register",
        json={"email": "anna@uni.edu", "password": "secret123", "full_name": "Anna Again"},
    )

    assert response.status_code == 409


def test_register_enforces_password_length(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"email": "short@uni.edu", "password": "short", "full_name": "Short Pass"},
    )
    assert response.status_code == 422


def test_login_me_logout_cycle(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    register(email="anna@uni.edu", password="secret123", student_number="202600123")

    response = client.post(
        "/api/auth/login", json={"identifier": "anna@uni.edu", "password": "secret123"}
    )
    assert response.status_code == 200
    assert "httponly" in response.headers["set-cookie"].lower()

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    payload = me.json()
    assert payload["user"]["email"] == "anna@uni.edu"
    assert payload["student_profile"]["student_number"] == "202600123"
    assert payload["admin_profile"] is None

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_register_rejects_duplicate_student_number(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    register(email="first@uni.edu", student_number="202600777")

    response = client.post(
        "/api/auth/register",
        json={
            "email": "second@uni.edu",
            "password": "secret123",
            "full_name": "Second Student",
            "student_number": "202600777",
        },
    )

    assert response.status_code == 409
    assert "student number" in response.json()["detail"].lower()


def test_register_rejects_blank_full_name(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"email": "blank@uni.edu", "password": "secret123", "full_name": "   "},
    )

    assert response.status_code == 422


def test_register_trims_full_name(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    body = register(full_name="  Anna Lee  ")

    assert body["full_name"] == "Anna Lee"


def test_login_rejects_wrong_password(
    client: TestClient, register: Callable[..., dict[str, object]]
) -> None:
    register(email="anna@uni.edu", password="secret123")

    response = client.post(
        "/api/auth/login", json={"identifier": "anna@uni.edu", "password": "wrong-password"}
    )
    assert response.status_code == 401


def test_me_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/students").status_code == 401


def test_students_cannot_read_the_directory(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
) -> None:
    register(email="anna@uni.edu")
    login("anna@uni.edu", "secret123")

    assert client.get("/api/students").status_code == 403
    assert client.get("/api/admins").status_code == 403


def test_staff_can_list_and_filter_students(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
    admin_user: User,
) -> None:
    anna = register(
        email="anna@uni.edu", full_name="Anna Lee", student_number="202600123"
    )
    bob = register(
        email="bob@uni.edu", full_name="Bob Stone", student_number="202600456"
    )
    cara = register(
        email="cara@uni.edu", full_name="Cara Diaz", student_number="202600789"
    )

    login(superadmin.email, "rootpass123")
    course = client.post(
        "/api/classes",
        json={
            "code": "robotics",
            "title": "Robotics Club",
            "description": "Build small robots in a team.",
            "category": "Engineering",
            "teacher_name": "Dr Novak",
            "capacity": 20,
            "location": "Lab 3",
            "status": "published",
            "owner_id": admin_user.id,
            "meetings": [
                {
                    "weekday": 2,
                    "start_time": "16:00:00",
                    "end_time": "17:30:00",
                    "room": "Lab 3",
                }
            ],
        },
    ).json()
    for email in ("anna@uni.edu", "bob@uni.edu"):
        login(email, "secret123")
        assert client.post(f"/api/classes/{course['id']}/membership").status_code == 201

    login("staff@uni.edu", "staffpass123")

    everything = client.get("/api/students").json()
    assert everything["total"] == 2
    assert {item["id"] for item in everything["items"]} == {anna["id"], bob["id"]}

    filtered = client.get("/api/students", params={"q": "202600456"}).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["email"] == "bob@uni.edu"
    assert filtered["items"][0]["profile"]["student_number"] == "202600456"

    # A known id outside the admin's clubs must look missing, not readable.
    assert client.get(f"/api/students/{bob['id']}").status_code == 200
    assert client.get(f"/api/students/{cara['id']}").status_code == 404


def test_login_locks_one_account_without_blocking_others(client: TestClient) -> None:
    payload = {"identifier": "target@uni.edu", "password": "wrong-password"}
    for _ in range(5):
        assert client.post("/api/auth/login", json=payload).status_code == 401

    blocked = client.post("/api/auth/login", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"]

    # Locking one identifier must not lock the whole site.
    other = client.post(
        "/api/auth/login",
        json={"identifier": "someone-else@uni.edu", "password": "wrong-password"},
    )
    assert other.status_code == 401


def test_successful_login_clears_the_failure_budget(
    client: TestClient,
    register: Callable[..., dict[str, object]],
) -> None:
    register(email="limit@uni.edu", password="secret123", full_name="Limit Tester")
    for _ in range(3):
        client.post(
            "/api/auth/login",
            json={"identifier": "limit@uni.edu", "password": "nope"},
        )
    ok = client.post(
        "/api/auth/login",
        json={"identifier": "limit@uni.edu", "password": "secret123"},
    )
    assert ok.status_code == 200
    for _ in range(5):
        client.post(
            "/api/auth/login",
            json={"identifier": "limit@uni.edu", "password": "nope"},
        )
    # Five fresh failures still fit before the sixth is refused.
    assert (
        client.post(
            "/api/auth/login",
            json={"identifier": "limit@uni.edu", "password": "nope"},
        ).status_code
        == 429
    )


def test_only_superadmin_can_reset_a_password(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
    admin_user: User,
) -> None:
    anna = register(email="reset@uni.edu", password="oldpass123", full_name="Reset Tester")

    login(admin_user.email, "staffpass123")
    denied = client.post(f"/api/students/{anna['id']}/reset-password")
    assert denied.status_code == 403

    login(superadmin.email, "rootpass123")
    issued = client.post(f"/api/students/{anna['id']}/reset-password")
    assert issued.status_code == 200, issued.text
    password = issued.json()["password"]
    assert len(password) == 14
    assert client.post("/api/students/9999/reset-password").status_code == 404

    old = client.post(
        "/api/auth/login", json={"identifier": "reset@uni.edu", "password": "oldpass123"}
    )
    assert old.status_code == 401
    login("reset@uni.edu", password)
