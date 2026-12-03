"""Runtime settings staff edit from the admin panel."""

from __future__ import annotations


def test_admin_sets_goatcounter_code(client, admin_user, login):
    login("staff@uni.edu", "staffpass123")

    response = client.put(
        "/api/admin/settings", json={"goatcounter_code": " SMbuClubs "}
    )
    assert response.status_code == 200, response.text
    assert response.json()["goatcounter_code"] == "smbuclubs"

    page = client.get("/")
    assert "smbuclubs.goatcounter.com/count" in page.text


def test_admin_clears_goatcounter_code(client, admin_user, login):
    login("staff@uni.edu", "staffpass123")
    client.put("/api/admin/settings", json={"goatcounter_code": "smbuclubs"})

    response = client.put("/api/admin/settings", json={"goatcounter_code": ""})
    assert response.status_code == 200, response.text
    assert response.json()["goatcounter_code"] == ""


def test_student_cannot_change_settings(client, register, login):
    register(email="stu@uni.edu", password="secret123", full_name="Stu Dent")
    login("stu@uni.edu", "secret123")

    response = client.put("/api/admin/settings", json={"goatcounter_code": "evil"})
    assert response.status_code == 403


def test_invalid_code_is_rejected(client, admin_user, login):
    login("staff@uni.edu", "staffpass123")

    response = client.put(
        "/api/admin/settings", json={"goatcounter_code": "Bad Code!"}
    )
    assert response.status_code == 422
