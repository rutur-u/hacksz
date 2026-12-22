"""Email confirmation and password recovery, with Resend replaced by an outbox."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app import mailer


@pytest.fixture()
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Pretend the mail provider is configured and record every message."""
    sent: list[dict[str, str]] = []
    monkeypatch.setattr(mailer, "configured", lambda: True)

    def fake_send(to: str, subject: str, html: str, text: str) -> bool:
        sent.append({"to": to, "subject": subject, "html": html, "text": text})
        return True

    monkeypatch.setattr(mailer, "send", fake_send)
    return sent


def _code_from(message: dict[str, str]) -> str:
    match = re.search(r"\b(\d{6})\b", message["text"])
    assert match is not None, message["text"]
    return match.group(1)


def _reset_token_from(message: dict[str, str]) -> str:
    match = re.search(r"reset_token=([A-Za-z0-9_\-]+)", message["text"])
    assert match is not None, message["text"]
    return match.group(1)


def test_register_sends_a_code_and_stays_pending(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    response = client.post(
        "/api/auth/register",
        json={"email": "pending@uni.edu", "password": "secret123", "full_name": "Pat Pending"},
    )

    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    assert len(outbox) == 1
    assert outbox[0]["to"] == "pending@uni.edu"
    assert len(_code_from(outbox[0])) == 6


def test_pending_account_cannot_sign_in(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "pending@uni.edu", "password": "secret123", "full_name": "Pat Pending"},
    )

    response = client.post(
        "/api/auth/login", json={"identifier": "pending@uni.edu", "password": "secret123"}
    )

    assert response.status_code == 403
    assert "confirm" in response.json()["detail"].lower()


def test_verify_email_activates_the_account(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "confirm@uni.edu", "password": "secret123", "full_name": "Con Firmed"},
    )

    wrong = client.post(
        "/api/auth/verify-email", json={"email": "confirm@uni.edu", "code": "000000"}
    )
    assert wrong.status_code == 400

    response = client.post(
        "/api/auth/verify-email",
        json={"email": "confirm@uni.edu", "code": _code_from(outbox[0])},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "active"
    assert "httponly" in response.headers["set-cookie"].lower()

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "confirm@uni.edu"


def test_a_code_survives_five_wrong_guesses_and_dies_on_the_sixth(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "brute@uni.edu", "password": "secret123", "full_name": "Brute Force"},
    )
    code = _code_from(outbox[0])

    for _ in range(5):
        client.post(
            "/api/auth/verify-email", json={"email": "brute@uni.edu", "code": "000000"}
        )

    response = client.post(
        "/api/auth/verify-email", json={"email": "brute@uni.edu", "code": code}
    )

    assert response.status_code == 400


def test_resend_is_silent_during_the_cooldown(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "again@uni.edu", "password": "secret123", "full_name": "Again Please"},
    )

    response = client.post(
        "/api/auth/resend-verification", json={"email": "again@uni.edu"}
    )

    assert response.status_code == 202
    assert len(outbox) == 1  # the cooldown swallowed the second message


def test_resend_never_reveals_unknown_addresses(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    response = client.post(
        "/api/auth/resend-verification", json={"email": "nobody@uni.edu"}
    )

    assert response.status_code == 202
    assert outbox == []


def test_forgot_password_sends_a_link(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "forget@uni.edu", "password": "secret123", "full_name": "For Getful"},
    )
    client.post("/api/auth/verify-email", json={"email": "forget@uni.edu", "code": _code_from(outbox[0])})
    client.post("/api/auth/logout")

    response = client.post("/api/auth/forgot-password", json={"email": "forget@uni.edu"})

    assert response.status_code == 202
    assert len(outbox) == 2
    assert outbox[1]["to"] == "forget@uni.edu"
    assert "reset_token=" in outbox[1]["text"]


def test_forgot_password_is_silent_for_unknown_addresses(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    response = client.post("/api/auth/forgot-password", json={"email": "nobody@uni.edu"})

    assert response.status_code == 202
    assert outbox == []


def test_reset_password_replaces_the_old_one_and_closes_sessions(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "reset@uni.edu", "password": "oldpass123", "full_name": "Re Setter"},
    )
    client.post(
        "/api/auth/verify-email", json={"email": "reset@uni.edu", "code": _code_from(outbox[0])}
    )
    assert client.get("/api/auth/me").status_code == 200

    client.post("/api/auth/forgot-password", json={"email": "reset@uni.edu"})
    token = _reset_token_from(outbox[1])

    response = client.post(
        "/api/auth/reset-password", json={"token": token, "password": "brandnew123"}
    )
    assert response.status_code == 200

    # The session opened by the confirmation is gone.
    assert client.get("/api/auth/me").status_code == 401

    old = client.post(
        "/api/auth/login", json={"identifier": "reset@uni.edu", "password": "oldpass123"}
    )
    assert old.status_code == 401
    new = client.post(
        "/api/auth/login", json={"identifier": "reset@uni.edu", "password": "brandnew123"}
    )
    assert new.status_code == 200


def test_reset_token_works_only_once(
    client: TestClient, outbox: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/register",
        json={"email": "once@uni.edu", "password": "oldpass123", "full_name": "Once Only"},
    )
    client.post(
        "/api/auth/verify-email", json={"email": "once@uni.edu", "code": _code_from(outbox[0])}
    )
    client.post("/api/auth/forgot-password", json={"email": "once@uni.edu"})
    token = _reset_token_from(outbox[1])

    first = client.post(
        "/api/auth/reset-password", json={"token": token, "password": "brandnew123"}
    )
    second = client.post(
        "/api/auth/reset-password", json={"token": token, "password": "another123"}
    )

    assert first.status_code == 200
    assert second.status_code == 400


def test_reset_rejects_a_bogus_token(client: TestClient) -> None:
    response = client.post(
        "/api/auth/reset-password",
        json={"token": "not-a-real-token-value", "password": "brandnew123"},
    )

    assert response.status_code == 400


def test_registration_opens_immediately_without_a_mail_provider(
    client: TestClient,
    register: Callable[..., dict[str, object]],
    login: Callable[[str, str], None],
) -> None:
    """No Resend key: nobody could confirm, so the account works at once."""
    body = register(email="local@uni.edu", password="secret123")

    assert body["status"] == "active"
    login("local@uni.edu", "secret123")
