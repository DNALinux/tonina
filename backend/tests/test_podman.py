"""Container commands must fit images with and without an ENTRYPOINT."""
import json
import subprocess

import pytest

from services import podman
from services.podman import PodmanClient, _apply_entrypoint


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
