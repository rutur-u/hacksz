"""Uploaded images are stored in the database and served from /media."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def test_staff_upload_returns_a_permanent_media_url(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")

    response = client.post(
        "/api/uploads",
        files={"image": ("cover.png", PNG_BYTES, "image/png")},
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["image_url"].startswith("/media/")
    assert body["filename"] == "cover.png"


def test_uploaded_image_is_served_with_a_long_cache(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")
    created = client.post(
        "/api/uploads",
        files={"image": ("cover.png", PNG_BYTES, "image/png")},
    ).json()

    served = client.get(created["image_url"])

    assert served.status_code == 200
    assert served.content == PNG_BYTES
    assert served.headers["content-type"] == "image/png"
    assert "immutable" in served.headers["cache-control"]


def test_file_type_comes_from_the_bytes_not_the_client_header(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")

    response = client.post(
        "/api/uploads",
        files={"image": ("photo.png", JPEG_BYTES, "image/png")},
    )

    assert response.status_code == 201
    served = client.get(response.json()["image_url"])
    assert served.headers["content-type"] == "image/jpeg"


def test_non_image_files_are_rejected(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")

    response = client.post(
        "/api/uploads",
        files={"image": ("payload.png", b"MZ\x90\x00fake-executable", "image/png")},
    )

    assert response.status_code == 415


def test_oversized_images_are_rejected(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")

    response = client.post(
        "/api/uploads",
        files={"image": ("huge.png", PNG_BYTES + b"\x00" * (2 * 1024 * 1024), "image/png")},
    )

    assert response.status_code == 413


def test_students_cannot_upload(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
) -> None:
    register(email="anna@uni.edu", password="secret123")
    login("anna@uni.edu", "secret123")

    response = client.post(
        "/api/uploads",
        files={"image": ("cover.png", PNG_BYTES, "image/png")},
    )

    assert response.status_code == 403


def test_unknown_media_token_returns_404(client: TestClient) -> None:
    assert client.get("/media/does-not-exist").status_code == 404
