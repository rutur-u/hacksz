"""Doubao translation fills i18n on save and never blocks the save itself."""

from __future__ import annotations

import json

from collections.abc import Callable

from fastapi.testclient import TestClient

from app import translation
from app.models import User


def _fake_translate(calls: list[tuple[dict[str, str], str]]):
    def fake(values: dict[str, str], target: str) -> dict[str, str]:
        calls.append((dict(values), target))
        return {field: f"[{target}] {text}" for field, text in values.items()}

    return fake


def test_saving_news_fills_both_locales(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
    monkeypatch,
) -> None:
    monkeypatch.setattr(translation, "enabled", lambda: True)
    calls: list[tuple[dict[str, str], str]] = []
    monkeypatch.setattr(translation, "translate_fields", _fake_translate(calls))

    login(admin_user.email, "staffpass123")
    response = client.post(
        "/api/news",
        json={
            "title": "Spring recruitment",
            "body": "Sign up for the spring semester before Friday.",
        },
    )

    assert response.status_code == 201, response.text
    post = response.json()
    assert post["i18n"]["ru"]["title"] == "[ru] Spring recruitment"
    assert post["i18n"]["zh"]["body"].startswith("[zh] ")
    assert post["i18n"]["ru"]["_provider"] == "doubao"
    assert {target for _, target in calls} == {"ru", "zh"}


def test_provider_failure_does_not_block_saving(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
    monkeypatch,
) -> None:
    monkeypatch.setattr(translation, "enabled", lambda: True)

    def boom(values: dict[str, str], target: str) -> dict[str, str]:
        raise translation.TranslationError("provider is offline")

    monkeypatch.setattr(translation, "translate_fields", boom)

    login(admin_user.email, "staffpass123")
    response = client.post("/api/news", json={"title": "Offline", "body": "Still saved."})

    assert response.status_code == 201, response.text
    assert response.json()["i18n"] is None


def test_manual_translation_is_kept_and_missing_locale_filled(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
    monkeypatch,
) -> None:
    monkeypatch.setattr(translation, "enabled", lambda: True)
    monkeypatch.setattr(translation, "translate_fields", _fake_translate([]))

    login(admin_user.email, "staffpass123")
    response = client.post(
        "/api/news",
        json={
            "title": "Open day",
            "body": "Meet the clubs on Saturday.",
            "i18n": {"ru": {"title": "День открытых дверей"}},
        },
    )

    assert response.status_code == 201, response.text
    post = response.json()
    assert post["i18n"]["ru"]["title"] == "День открытых дверей"
    assert post["i18n"]["zh"]["title"] == "[zh] Open day"


def test_editing_text_requests_a_fresh_translation(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
    monkeypatch,
) -> None:
    monkeypatch.setattr(translation, "enabled", lambda: True)
    calls: list[tuple[dict[str, str], str]] = []
    monkeypatch.setattr(translation, "translate_fields", _fake_translate(calls))

    login(admin_user.email, "staffpass123")
    created = client.post("/api/news", json={"title": "First title", "body": "Body text."})
    assert created.status_code == 201, created.text
    news_id = created.json()["id"]
    calls.clear()

    updated = client.patch(f"/api/news/{news_id}", json={"title": "Second title"})

    assert updated.status_code == 200, updated.text
    assert updated.json()["i18n"]["ru"]["title"] == "[ru] Second title"
    assert calls, "changed text must be translated again"


def test_translation_is_off_without_credentials(
    client: TestClient,
    admin_user: User,
    login: Callable[[str, str], None],
    monkeypatch,
) -> None:
    monkeypatch.setattr(translation, "enabled", lambda: False)
    monkeypatch.setattr(
        translation,
        "translate_fields",
        lambda values, target: (_ for _ in ()).throw(AssertionError("must not call")),
    )

    login(admin_user.email, "staffpass123")
    response = client.post("/api/news", json={"title": "No key", "body": "Plain text."})

    assert response.status_code == 201, response.text
    assert response.json()["i18n"] is None


def test_backfill_aborts_fast_when_the_key_is_rejected(monkeypatch, capsys) -> None:
    """A bad key must fail in seconds with a clear hint, not after every record."""
    from app import cli

    monkeypatch.setattr(translation, "enabled", lambda: True)

    def rejected(values: dict[str, str], target: str) -> dict[str, str]:
        raise translation.TranslationError("HTTP Error 401: Unauthorized")

    monkeypatch.setattr(translation, "translate_fields", rejected)

    assert cli.main(["translate-content"]) == 1
    output = capsys.readouterr().out
    assert "401" in output
    assert "ARK_API_KEY" in output
    assert "Translated" not in output


def test_translation_retries_once_after_a_timeout(monkeypatch) -> None:
    """Overseas TLS handshakes drop now and then; the second attempt should win."""

    class Reply:
        def __enter__(self) -> Reply:
            return self

        def __exit__(self, *args: object) -> bool:
            return False

        def read(self) -> bytes:
            content = json.dumps({"title": "Привет"}, ensure_ascii=False)
            body = {"choices": [{"message": {"content": content}}]}
            return json.dumps(body, ensure_ascii=False).encode("utf-8")

    calls = {"count": 0}

    def fake_urlopen(request: object, timeout: float) -> Reply:
        calls["count"] += 1
        if calls["count"] == 1:
            raise TimeoutError("The read operation timed out")
        return Reply()

    monkeypatch.setattr(translation.urllib.request, "urlopen", fake_urlopen)

    result = translation.translate_fields({"title": "Hello"}, "ru")

    assert result == {"title": "Привет"}
    assert calls["count"] == 2
