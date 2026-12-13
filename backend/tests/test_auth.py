import pytest
from django.contrib.auth import get_user_model

pytestmark = pytest.mark.django_db


def test_login_and_me(api_client):
    get_user_model().objects.create_user(username="alice", password="pw-alice-123")
    response = api_client.post(
        "/api/v1/auth/login/", {"username": "alice", "password": "pw-alice-123"}
    )
    assert response.status_code == 200
    assert response.data["user"]["username"] == "alice"
    assert response.data["csrfToken"]

    me = api_client.get("/api/v1/auth/me/")
    assert me.status_code == 200
    assert me.data["user"]["username"] == "alice"


def test_login_rejects_bad_credentials(api_client):
    get_user_model().objects.create_user(username="alice", password="pw-alice-123")
    response = api_client.post(
        "/api/v1/auth/login/", {"username": "alice", "password": "wrong"}
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "invalid_credentials"


def test_me_requires_authentication(api_client):
    response = api_client.get("/api/v1/auth/me/")
    assert response.status_code == 403


def test_logout(api_client):
    get_user_model().objects.create_user(username="alice", password="pw-alice-123")
    api_client.post("/api/v1/auth/login/", {"username": "alice", "password": "pw-alice-123"})
    assert api_client.get("/api/v1/auth/me/").status_code == 200
    assert api_client.post("/api/v1/auth/logout/").status_code == 204
    assert api_client.get("/api/v1/auth/me/").status_code == 403
