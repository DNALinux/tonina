import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apps.agent import mcp_server
from apps.files import remote
from services.paths import workspace_root

pytestmark = pytest.mark.django_db


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):
        if self.path == "/data.csv":
            body = b"Sample,Group,Value\nS1,A,1\nS2,B,2\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/data.csv")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/disposition":
            body = b"x,y\n1,2\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header(
                "Content-Disposition", "attachment; filename*=UTF-8''my%20table.csv"
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/page":
            body = b"<html><body><a href='/data.csv'>download</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/binary":
            body = b"\x00\x01\x02\x03"
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/big":
            body = b"A" * 4096
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = b"not found"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


@pytest.fixture
def http_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def allow_local(monkeypatch):
    monkeypatch.setattr(remote, "_public_ip", lambda value: True)


def test_download_url_streams_to_workspace_without_approval(
    workspace, http_server, allow_local
):
    result = remote.download_url(workspace, f"{http_server}/data.csv")
    assert result["path"] == "data/downloads/data.csv"
    assert result["content_type"].startswith("text/csv")
    assert result["size_bytes"] == 33
    target = workspace_root(workspace) / result["path"]
    assert target.read_bytes() == b"Sample,Group,Value\nS1,A,1\nS2,B,2\n"
    second = remote.download_url(workspace, f"{http_server}/data.csv")
    assert second["path"] == "data/downloads/data-1.csv"


def test_download_follows_redirect_and_uses_content_disposition(
    workspace, http_server, allow_local
):
    result = remote.download_url(workspace, f"{http_server}/redirect")
    assert result["path"] == "data/downloads/data.csv"
    result = remote.download_url(
        workspace, f"{http_server}/disposition", path="data/custom/"
    )
    assert result["path"] == "data/custom/my_table.csv"
    assert (workspace_root(workspace) / result["path"]).read_bytes() == b"x,y\n1,2\n"


def test_download_enforces_size_limit_and_cleans_partial_file(
    workspace, http_server, allow_local, settings
):
    settings.DNALINUX_MAX_DOWNLOAD_BYTES = 100
    with pytest.raises(remote.RemoteTooLarge):
        remote.download_url(workspace, f"{http_server}/big")
    parent = workspace_root(workspace) / "data" / "downloads"
    assert list(parent.glob("*")) == []


def test_download_blocks_private_network_addresses(workspace, http_server):
    with pytest.raises(remote.RemoteError):
        remote.download_url(workspace, f"{http_server}/data.csv")


def test_fetch_url_text_reads_pages_and_rejects_binary(
    workspace, http_server, allow_local
):
    result = remote.fetch_text(f"{http_server}/page")
    assert "download" in result["text"]
    assert result["truncated"] is False
    with pytest.raises(remote.RemoteError, match="not text"):
        remote.fetch_text(f"{http_server}/binary")


def test_mcp_download_url_returns_workspace_file(
    workspace, user, http_server, allow_local
):
    result = mcp_server.tool_download_url(
        {"workspace_id": str(workspace.id), "url": f"{http_server}/data.csv"},
        user,
    )
    assert result["relative_path"] == "data/downloads/data.csv"
    assert result["path"] == "/workspace/data/downloads/data.csv"
    assert result["file_id"]
    assert "without an approval prompt" in result["message"]
    assert "download_url" in mcp_server.HANDLERS
    assert "fetch_url_text" in mcp_server.HANDLERS
