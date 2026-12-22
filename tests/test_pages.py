"""Smoke tests for the page shell.

Run with:  pytest
"""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_api_schema_is_not_public() -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_home_page_renders() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Every club on campus" in response.text
    assert "News &amp; updates" in response.text
    for title in ("Register", "Find a club", "My clubs", "Club administration"):
        assert f"<h3>{title}</h3>" in response.text, title


def test_working_feature_pages_render() -> None:
    expected = {
        "/register": ("Create an account", "js/auth.js"),
        "/classes": ("Find a club", "js/classes.js"),
        "/my-classes": ("My clubs", "js/my-classes.js"),
        "/admin": ("Club administration", "js/admin.js"),
    }
    for path, markers in expected.items():
        response = client.get(path)
        assert response.status_code == 200, path
        for marker in markers:
            assert marker in response.text, (path, marker)
        assert "Planned" not in response.text, path


def test_register_page_offers_confirmation_and_recovery() -> None:
    response = client.get("/register")
    assert response.status_code == 200
    assert 'id="forgot-form"' in response.text
    assert 'id="verify-panel"' in response.text
    assert 'id="reset-form"' in response.text
    assert 'id="verify-code"' in response.text


def test_class_detail_page_renders() -> None:
    response = client.get("/classes/42")
    assert response.status_code == 200
    assert 'data-class-id="42"' in response.text
    assert "Return to the catalogue" in response.text
    assert "js/class-detail.js" in response.text
    assert "<title>Find a club" in response.text


def test_staff_navigation_is_hidden_until_authorised() -> None:
    response = client.get("/")
    assert "data-staff-link hidden" in response.text
    assert "js/site.js" in response.text


def test_healthz_responds_for_keep_alive() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_head_requests_reuse_get_routes() -> None:
    for path in ("/", "/healthz", "/classes"):
        response = client.head(path)
        assert response.status_code == 200, path
        assert response.content == b"", path


def test_api_responses_declare_utf8() -> None:
    response = client.get("/api/classes")
    assert response.status_code == 200
    assert "charset=utf-8" in response.headers["content-type"]


def test_footer_has_no_skeleton_wording() -> None:
    response = client.get("/")
    assert "skeleton build" not in response.text
    assert "still being built" not in response.text


def test_stylesheet_is_served() -> None:
    response = client.get("/static/css/style.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")


def test_assets_and_pages_are_revalidated() -> None:
    for path in ("/", "/static/css/style.css", "/static/js/site.js"):
        response = client.get(path)
        assert response.headers["cache-control"] == "no-cache", path


def test_panda_favicon_is_served() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.text.count("/static/images/panda-favicon.svg") == 1

    icon = client.get("/static/images/panda-favicon.svg")
    assert icon.status_code == 200
    assert icon.headers["content-type"].startswith("image/svg+xml")

    touch = client.get("/static/images/panda-icon-512.png")
    assert touch.status_code == 200
    assert touch.headers["content-type"] == "image/png"
