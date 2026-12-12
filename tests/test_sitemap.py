"""The sitemap lists every public page search engines may index."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.models import User


def test_sitemap_lists_public_news_alongside_clubs(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
) -> None:
    login(admin_user.email, "staffpass123")
    created = client.post(
        "/api/news",
        json={
            "title": "Sitemap news",
            "body": "A public announcement that search engines should index.",
            "audience": "public",
        },
    )
    assert created.status_code == 201, created.text
    news_id = created.json()["id"]

    body = client.get("/sitemap.xml").text

    assert "<urlset" in body
    assert "/classes</loc>" in body
    assert f"/news/{news_id}</loc>" in body
