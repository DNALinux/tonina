from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.tool_catalog.management.commands import check_image_digests as command


def _run(monkeypatch, hub: dict) -> str:
    monkeypatch.setattr(
        command, "pinned_images", lambda: [("dnalinux/bwa", "1", "sha256:pin")]
    )
    monkeypatch.setattr(command, "hub_digest", lambda repository, ref: hub.get(ref))
    out = StringIO()
    call_command("check_image_digests", stdout=out)
    return out.getvalue()


def test_reports_unchanged_and_moved_tags(monkeypatch):
    assert "up to date" in _run(monkeypatch, {"1": "sha256:pin"})
    moved = _run(monkeypatch, {"1": "sha256:new", "sha256:pin": "sha256:pin"})
    assert "tag now points to sha256:new" in moved


def test_fails_when_the_pinned_image_is_gone(monkeypatch):
    with pytest.raises(CommandError):
        _run(monkeypatch, {"1": "sha256:new"})


def test_every_catalog_image_is_checked():
    names = {repository for repository, _, _ in command.pinned_images()}
    assert {"python", "dnalinux/fastqc"} <= names
