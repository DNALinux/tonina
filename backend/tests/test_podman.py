"""Container commands must fit images with and without an ENTRYPOINT."""
import json
import subprocess

import pytest

from services import podman
from services.podman import (
    ImageArchitectureError,
    PodmanClient,
    _apply_entrypoint,
    ensure_image,
)


@pytest.mark.parametrize(
    ("entrypoint", "argv", "options", "args"),
    [
        ([], ["fastqc", "a.fq"], [], ["fastqc", "a.fq"]),
        (["samtools"], ["samtools", "sort", "a.bam"], [], ["sort", "a.bam"]),
        (["/usr/bin/bwa"], ["bwa", "index", "r.fa"], [], ["index", "r.fa"]),
        (["bwa"], ["bwa"], [], []),
        # Only the leading program name is dropped.
        (["samtools"], ["samtools", "samtools"], [], ["samtools"]),
        # A different program replaces the ENTRYPOINT.
        (["samtools"], ["sh", "-c", "ls"], ["--entrypoint", "sh"], ["-c", "ls"]),
        # An ENTRYPOINT with fixed arguments is used only on a full match.
        (["python", "-m", "tool"], ["python", "-m", "tool", "x"], [], ["x"]),
        (
            ["python", "-m", "tool"],
            ["python", "x.py"],
            ["--entrypoint", "python"],
            ["x.py"],
        ),
        # Launchers exec whatever they receive.
        (["tini", "--"], ["pear", "-f", "a"], [], ["pear", "-f", "a"]),
        (["/app/entrypoint.sh"], ["tool", "x"], [], ["tool", "x"]),
    ],
)
def test_apply_entrypoint(entrypoint, argv, options, args):
    assert _apply_entrypoint(entrypoint, argv) == (options, args)


@pytest.mark.parametrize(
    ("entrypoint", "argv", "tail"),
    [
        (None, ["samtools", "index", "a.bam"], ["IMAGE", "samtools", "index", "a.bam"]),
        (["samtools"], ["samtools", "index", "a.bam"], ["IMAGE", "index", "a.bam"]),
        (["samtools"], ["ls", "-l"], ["--entrypoint", "ls", "IMAGE", "-l"]),
    ],
)
def test_run_container_reads_image_entrypoint(
    tmp_path, monkeypatch, entrypoint, argv, tail
):
    image = "docker.io/dnalinux/samtools:test"
    client = PodmanClient(binary="podman")
    payload = json.dumps([{"Config": {"Entrypoint": entrypoint}}])
    monkeypatch.setattr(
        client,
        "_run",
        lambda command, timeout: subprocess.CompletedProcess(command, 0, payload, ""),
    )
    commands = []
    real_popen = subprocess.Popen

    def fake_popen(command, **kwargs):
        commands.append(command)
        return real_popen(["true"], **kwargs)

    monkeypatch.setattr(podman.subprocess, "Popen", fake_popen)
    result = client.run_container(
        name="test",
        image=image,
        argv=argv,
        host_workspace=tmp_path,
        memory_gb=1,
        cpus=1,
        wall_time_seconds=10,
        workspace=object(),
    )
    assert result.exit_code == 0
    expected = [image if part == "IMAGE" else part for part in tail]
    assert commands[0][-len(expected) :] == expected
    assert ("--entrypoint" in commands[0]) == ("--entrypoint" in tail)


class _Host(PodmanClient):
    """An amd64 host with one image, or none."""

    def __init__(self, on_disk, on_hub="amd64"):
        super().__init__("podman")
        self.on_disk, self.on_hub, self.pulls = on_disk, on_hub, 0

    def image_exists(self, ref):
        return self.on_disk is not None

    def inspect_image(self, ref):
        return {"Architecture": self.on_disk}

    def pull(self, ref):
        self.pulls += 1
        self.on_disk = self.on_hub


@pytest.mark.parametrize(
    ("on_disk", "pulls"),
    [("amd64", 0), (None, 1), ("arm64", 1)],
    ids=["ready", "missing", "for another processor"],
)
def test_ensure_image_pulls_only_when_needed(monkeypatch, on_disk, pulls):
    monkeypatch.setattr(podman.platform, "machine", lambda: "x86_64")
    client = _Host(on_disk)
    ensure_image(client, "tool@sha256:aa")
    assert (client.on_disk, client.pulls) == ("amd64", pulls)


def test_ensure_image_fails_when_the_hub_has_no_version_for_this_host(monkeypatch):
    monkeypatch.setattr(podman.platform, "machine", lambda: "x86_64")
    with pytest.raises(ImageArchitectureError):
        ensure_image(_Host("arm64", on_hub="arm64"), "tool@sha256:aa")
