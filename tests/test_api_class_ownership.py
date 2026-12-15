"""Class ownership: teachers manage only the clubs assigned to them."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User

CLASS = {
    "code": "robotics",
    "title": "Robotics Club",
    "description": "Build small robots in a team.",
    "category": "Engineering",
    "teacher_name": "Dr Novak",
    "capacity": 20,
    "location": "Lab 3",
    "status": "published",
    "meetings": [
        {
            "weekday": 0,
            "start_time": "10:00:00",
            "end_time": "11:00:00",
            "room": "Lab 1",
        }
    ],
}

MEETING = {
    "weekday": 2,
    "start_time": "16:00:00",
    "end_time": "17:30:00",
    "room": "Lab 3",
    "audience": "everyone",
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


def test_teachers_see_only_the_classes_they_own(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    owned = _create_class(client, superadmin, login, owner_id=admin_user.id)
    _create_class(client, superadmin, login, code="chorus", title="Choir")

    login(admin_user.email, "staffpass123")
    managed = client.get("/api/classes?scope=managed")
    assert managed.status_code == 200
    assert [item["id"] for item in managed.json()["items"]] == [owned["id"]]

    # The public catalogue still lists every published club.
    public = client.get("/api/classes")
    assert public.json()["total"] >= 2


def test_teachers_cannot_touch_someone_elses_class(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    foreign = _create_class(client, superadmin, login)

    login(admin_user.email, "staffpass123")
    meeting = client.post(f"/api/classes/{foreign['id']}/meetings", json=MEETING)
    assert meeting.status_code == 403, meeting.text

    members = client.get(f"/api/classes/{foreign['id']}/memberships")
    assert members.status_code == 403, members.text


def test_teachers_manage_their_own_class(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    owned = _create_class(client, superadmin, login, owner_id=admin_user.id)

    login(admin_user.email, "staffpass123")
    meeting = client.post(f"/api/classes/{owned['id']}/meetings", json=MEETING)
    assert meeting.status_code == 201, meeting.text
    assert client.get(f"/api/classes/{owned['id']}/memberships").status_code == 200


def test_classes_can_be_created_without_an_owner(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    course = _create_class(client, superadmin, login)
    assert course["created_by_id"] is None

    # An unassigned class is managed by the main admin only.
    login(admin_user.email, "staffpass123")
    assert (
        client.post(f"/api/classes/{course['id']}/meetings", json=MEETING).status_code
        == 403
    )
    assert client.get("/api/classes?scope=managed").json()["items"] == []

    # The owner can be assigned later, and cleared again.
    login(superadmin.email, "rootpass123")
    assigned = client.patch(
        f"/api/classes/{course['id']}", json={"owner_id": admin_user.id}
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["created_by_id"] == admin_user.id

    cleared = client.patch(
        f"/api/classes/{course['id']}", json={"owner_id": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["created_by_id"] is None


def test_superadmin_reassigns_a_class_owner(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    course = _create_class(client, superadmin, login)

    login(superadmin.email, "rootpass123")
    updated = client.patch(
        f"/api/classes/{course['id']}", json={"owner_id": admin_user.id}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["created_by_id"] == admin_user.id

    login(admin_user.email, "staffpass123")
    managed = client.get("/api/classes?scope=managed")
    assert [item["id"] for item in managed.json()["items"]] == [course["id"]]


def test_admins_do_not_see_other_drafts(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    published = _create_class(client, superadmin, login, owner_id=admin_user.id)
    own_draft = _create_class(
        client,
        superadmin,
        login,
        code="drafty",
        status="draft",
        owner_id=admin_user.id,
    )
    foreign_draft = _create_class(
        client, superadmin, login, code="secret", title="Secret club", status="draft"
    )

    login(admin_user.email, "staffpass123")
    ids = {item["id"] for item in client.get("/api/classes").json()["items"]}
    assert {published["id"], own_draft["id"]} <= ids
    assert foreign_draft["id"] not in ids
    assert client.get(f"/api/classes/{foreign_draft['id']}").status_code == 404
    assert client.get(f"/api/classes/{own_draft['id']}").status_code == 200


def test_admins_manage_news_only_for_their_clubs(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    owned = _create_class(client, superadmin, login, owner_id=admin_user.id)
    foreign = _create_class(client, superadmin, login, code="chorus", title="Choir")

    login(superadmin.email, "rootpass123")
    foreign_post = client.post(
        "/api/news",
        json={
            "title": "Choir update",
            "body": "Members-only choir news.",
            "class_id": foreign["id"],
            "audience": "members",
        },
    )
    assert foreign_post.status_code == 201, foreign_post.text
    foreign_id = foreign_post.json()["id"]

    login(admin_user.email, "staffpass123")
    assert client.get(f"/api/news/{foreign_id}").status_code == 404
    assert (
        client.patch(f"/api/news/{foreign_id}", json={"title": "Hijack"}).status_code
        == 403
    )
    assert client.delete(f"/api/news/{foreign_id}").status_code == 403
    assert (
        client.post(
            "/api/news",
            json={
                "title": "Choir update",
                "body": "Members-only choir news.",
                "class_id": foreign["id"],
                "audience": "members",
            },
        ).status_code
        == 403
    )

    own_post = client.post(
        "/api/news",
        json={
            "title": "Robotics update",
            "body": "Members-only robotics news.",
            "class_id": owned["id"],
            "audience": "members",
        },
    )
    assert own_post.status_code == 201, own_post.text


def test_managed_scope_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/classes?scope=managed").status_code == 401


def test_campus_news_belongs_to_its_author(
    client: TestClient,
    superadmin: User,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(superadmin.email, "rootpass123")
    created = client.post(
        "/api/news",
        json={"title": "Campus announcement", "body": "Open to everyone."},
    )
    assert created.status_code == 201, created.text
    news_id = created.json()["id"]

    login(admin_user.email, "staffpass123")
    hijack = client.patch(f"/api/news/{news_id}", json={"title": "Hijack"})
    assert hijack.status_code == 403
    assert client.delete(f"/api/news/{news_id}").status_code == 403

    # The author still owns it, and a superadmin may step in.
    login(superadmin.email, "rootpass123")
    assert client.patch(f"/api/news/{news_id}", json={"title": "Updated"}).status_code == 200


def test_my_classes_lists_joined_clubs(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
    superadmin: User,
) -> None:
    course = _create_class(client, superadmin, login)
    members_meeting = {
        **MEETING,
        "weekday": 4,
        "start_time": "18:00:00",
        "end_time": "19:00:00",
        "audience": "members",
    }
    assert (
        client.post(
            f"/api/classes/{course['id']}/meetings", json=members_meeting
        ).status_code
        == 201
    )

    register(email="anna@uni.edu")
    login("anna@uni.edu", "secret123")
    assert client.get("/api/classes/mine").json()["total"] == 0
    assert client.post(f"/api/classes/{course['id']}/membership").status_code == 201

    mine = client.get("/api/classes/mine").json()
    assert mine["total"] == 1
    assert mine["items"][0]["id"] == course["id"]
    # Visitors do not see members-only meeting slots yet.
    assert [item["audience"] for item in mine["items"][0]["meetings"]] == ["everyone"]

    client.cookies.clear()
    assert client.get("/api/classes/mine").status_code == 401
