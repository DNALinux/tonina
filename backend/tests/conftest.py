import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.catalogs import services as catalogs
from apps.workspaces.services import create_workspace


@pytest.fixture(autouse=True)
def no_run_reply_watcher(monkeypatch):
    """Requests start a background check for ended runs; tests call it themselves."""
    monkeypatch.setattr("apps.chat.run_replies.ensure_watching", lambda: None)


@pytest.fixture
def workspace_root(tmp_path, settings):
    root = tmp_path / "workspaces"
    settings.DNALINUX_WORKSPACE_ROOT = root
    settings.DNALINUX_S3_STATE_DIR = tmp_path / "dnalinux-s3"
    settings.DNALINUX_S3_ENABLED = False
    settings.DNALINUX_S3_BUCKET = ""
    settings.DNALINUX_S3_PREFIX = ""
    settings.DNALINUX_S3_REGION = ""
    settings.DNALINUX_S3_ENDPOINT_URL = ""
    settings.DNALINUX_S3_ACCESS_KEY_ID = ""
    settings.DNALINUX_S3_SECRET_ACCESS_KEY = ""
    settings.DNALINUX_S3_FORCE_PATH_STYLE = False
    return root


def _user_with_everything(username, password):
    """Tests use tools from every catalog, not only the default one."""
    user = get_user_model().objects.create_user(username=username, password=password)
    catalogs.select(user, None)
    return user


@pytest.fixture
def user(db):
    return _user_with_everything("alice", "pw-alice-123")


@pytest.fixture
def other_user(db):
    return _user_with_everything("bob", "pw-bob-123")


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def auth_client(api_client, user):
    api_client.force_authenticate(user=user)
    return api_client


@pytest.fixture
def other_client(other_user):
    client = APIClient()
    client.force_authenticate(user=other_user)
    return client


@pytest.fixture
def workspace(workspace_root, user):
    return create_workspace(user, "Test Workspace")


@pytest.fixture
def workspace_url(workspace):
    return f"/api/v1/workspaces/{workspace.id}/"


@pytest.fixture
def conversation(workspace):
    from apps.chat.models import Conversation

    return Conversation.objects.create(workspace=workspace)


@pytest.fixture
def session_cookie(user):
    from django.test import Client

    client = Client()
    assert client.login(username=user.username, password="pw-alice-123")
    return client.cookies["sessionid"].value
