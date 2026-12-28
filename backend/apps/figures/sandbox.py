"""Isolated execution for authored figure code.

The generated entrypoint never receives a workspace mount. It sees a writable
fresh run directory at ``/ftmp`` and read-only snapshots at ``/ftmp/draft`` and
``/ftmp/input``. Only allowlisted regular files from the run directory are
imported after exit.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from services.podman import PodmanClient, PodmanError

from .config import runtime_config


class SandboxError(Exception):
    pass


@dataclass(frozen=True)
class SandboxPaths:
    root: Path
    work: Path
    sealed_draft: Path
    sealed_input: Path

    @property
    def imported(self) -> Path:
        return self.root / "imported"


@dataclass
class SandboxResult:
    exit_code: int
    log: str
    timed_out: bool = False
    output_limit_exceeded: bool = False


def make_paths(root: Path) -> SandboxPaths:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    work = root / "work"
    draft = root / "sealed" / "draft"
    inputs = root / "sealed" / "input"
    for path in (work, draft, inputs):
        path.mkdir(parents=True, exist_ok=True)
    # The container runs as an unprivileged user that may map to a subuid on
    # the host. It can write only the disposable run directory.
    os.chmod(work, 0o777)
    for name in ("draft", "input"):
        (work / name).mkdir(exist_ok=True)
        os.chmod(work / name, 0o777)
    return SandboxPaths(
        root=root,
        work=work,
        sealed_draft=draft,
        sealed_input=inputs,
    )


def seal_tree(directory: Path) -> None:
    for root, dirs, files in os.walk(directory):
        os.chmod(root, 0o555)
        for name in dirs:
            os.chmod(Path(root) / name, 0o555)
        for name in files:
            os.chmod(Path(root) / name, 0o444)


def image_reference_for_run() -> tuple[str, str]:
    """Return a fully qualified digest reference and its expected digest."""
    runtime = runtime_config()
    ref = PodmanClient.qualify_image_ref(
        f"{runtime.image_repository}@{runtime.image_digest}"
    )
    return ref, runtime.image_digest


def ensure_pinned_image(client: PodmanClient | None = None) -> tuple[str, str]:
    """Pull if needed, verify architecture, and require the deployment pin."""
    runtime = runtime_config()
    client = client or PodmanClient()
    tag_ref = runtime.image_ref
    if not client.image_exists(tag_ref):
        client.pull(tag_ref)
    client.verify_architecture(tag_ref)
    digests = client.resolve_digests(tag_ref)
    if runtime.image_digest not in digests:
        raise SandboxError(
            "The resolved BioFigure image digest does not match "
            "DNALINUX_FIGURES_DIGEST; refusing to run."
        )
    ref = PodmanClient.qualify_image_ref(
        f"{runtime.image_repository}@{runtime.image_digest}"
    )
    return ref, runtime.image_digest


def build_command(
    *,
    binary: str,
    name: str,
    image: str,
    work: Path,
    sealed_draft: Path | None,
    sealed_input: Path | None,
    argv: list[str],
    memory_gb: float,
    cpus: float,
    pids_limit: int,
    timeout_seconds: int,
) -> list[str]:
    command = [
        binary,
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--init",
        "--user",
        "65534:65534",
        "--workdir",
        "/ftmp",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,size=128m",
        "--volume",
        f"{work}:/ftmp:rw",
    ]
    if sealed_draft is not None:
        command.extend(["--volume", f"{sealed_draft}:/ftmp/draft:ro"])
    if sealed_input is not None:
        command.extend(["--volume", f"{sealed_input}:/ftmp/input:ro"])
    command.extend(
        [
            "--memory",
            f"{memory_gb}g",
            "--cpus",
            str(cpus),
            "--pids-limit",
            str(pids_limit),
            "--ulimit",
            f"fsize={int(settings.DNALINUX_FIGURES_MAX_OUTPUT_BYTES)}",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--network",
            "none",
            "--env",
            "HOME=/ftmp",
            "--env",
            "TMPDIR=/tmp",
            "--env",
            "LANG=C.UTF-8",
            "--env",
            "BIOFIGURE_DRAFT_DIR=/ftmp/draft",
            "--env",
            "BIOFIGURE_INPUT_DIR=/ftmp/input",
            "--env",
            "BIOFIGURE_OUTPUT_DIR=/ftmp/results",
            "--env",
            "BIOFIGURE_RESULT_DIR=/ftmp/results",
            "--env",
            "BIOFIGURE_SKILL_ROOT=/opt/biofigure",
            "--env",
            "BIOFIGURE_SKILL=/opt/biofigure",
            "--env",
            "BIOFIGURE_AUTHORIZATION=/ftmp/authorization.json",
            "--env",
            "R_GSCMD=/ftmp/gs",
            image,
            *argv,
        ]
    )
    return command


def _tree_usage(directory: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for root, dirs, files in os.walk(directory, followlinks=False):
        for name in files:
            path = Path(root) / name
            try:
                stat = path.lstat()
            except OSError:
                continue
            if path.is_symlink() or not path.is_file():
                continue
            total += stat.st_size
            count += 1
    return total, count


def run_isolated(
    paths: SandboxPaths,
    *,
    image: str,
    argv: list[str],
    timeout_seconds: int,
    memory_gb: float,
    cpus: float,
    pids_limit: int | None = None,
    mount_draft: bool = True,
    mount_input: bool = True,
    on_log=None,
    log_limit: int | None = None,
) -> SandboxResult:
    name = f"dnalinux-figure-{uuid.uuid4().hex[:12]}"
    binary = settings.DNALINUX_PODMAN_BINARY
    command = build_command(
        binary=binary,
        name=name,
        image=image,
        work=paths.work,
        sealed_draft=paths.sealed_draft if mount_draft else None,
        sealed_input=paths.sealed_input if mount_input else None,
        argv=argv,
        memory_gb=memory_gb,
        cpus=cpus,
        pids_limit=pids_limit
        or int(getattr(settings, "DNALINUX_CONTAINER_PIDS_LIMIT", 512)),
        timeout_seconds=timeout_seconds,
    )

    lines: list[str] = []
    log_limit = log_limit if log_limit is not None else settings.DNALINUX_LOG_TAIL_BYTES

    def reader(stream):
        try:
            for raw in stream:
                line = raw.rstrip("\n")
                if not line:
                    continue
                lines.append(line)
                size = sum(len(item) + 1 for item in lines)
                while size > log_limit and lines:
                    size -= len(lines.pop(0)) + 1
                if on_log is not None:
                    on_log(line)
        except Exception:
            pass

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        bufsize=1,
        start_new_session=True,
    )
    assert process.stdout is not None
    thread = threading.Thread(target=reader, args=(process.stdout,), daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout_seconds
    timed_out = False
    output_limit_exceeded = False
    while process.poll() is None:
        if time.monotonic() >= deadline:
            timed_out = True
            _terminate(process)
            break
        total, count = _tree_usage(paths.work)
        if (
            total > settings.DNALINUX_FIGURES_MAX_OUTPUT_BYTES
            or count > settings.DNALINUX_FIGURES_MAX_OUTPUT_FILES
        ):
            output_limit_exceeded = True
            _terminate(process)
            break
        time.sleep(0.25)
    try:
        returncode = process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        returncode = process.wait(timeout=10)
    thread.join(timeout=2)
    # Always remove the container, including after timeouts.
    try:
        subprocess.run(
            [binary, "rm", "-f", name],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except Exception:
        pass
    return SandboxResult(
        exit_code=returncode,
        log="\n".join(lines)[-log_limit:],
        timed_out=timed_out,
        output_limit_exceeded=output_limit_exceeded,
    )


def _terminate(process: subprocess.Popen) -> None:
    try:
        os.killpg(os.getpgid(process.pid), 15)
    except OSError:
        try:
            process.terminate()
        except OSError:
            return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(process.pid), 9)
        except OSError:
            try:
                process.kill()
            except OSError:
                pass


def stage_draft(paths: SandboxPaths, files: list[dict]) -> None:
    for item in files:
        target = paths.sealed_draft / item["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8")
    seal_tree(paths.sealed_draft)


def stage_inputs(paths: SandboxPaths, workspace, inputs: list[dict]) -> None:
    from services.paths import resolve_workspace_path

    for item in inputs:
        rel, host = resolve_workspace_path(
            workspace, item["path"], must_exist=True
        )
        target = paths.sealed_input / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(host, target)
    seal_tree(paths.sealed_input)


def remove_tree(path: Path) -> bool:
    """Remove a disposable tree, including files created by a mapped subuid.

    Container output is owned by the container's unprivileged UID, which is a
    subuid on the host. A plain host ``rmtree`` cannot delete those non-empty
    directories; fall back to ``podman unshare``, which has the matching map.
    """
    if not path.exists():
        return True
    try:
        shutil.rmtree(path)
        return not path.exists()
    except OSError:
        pass
    try:
        subprocess.run(
            [
                settings.DNALINUX_PODMAN_BINARY,
                "unshare",
                "rm",
                "-rf",
                "--one-file-system",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return not path.exists()


def import_artifacts(paths: SandboxPaths) -> list[dict]:
    """Import only allowlisted, signature-checked regular files."""
    imported_root = paths.imported
    imported_root.mkdir(parents=True, exist_ok=True)
    allowed = {".png", ".pdf", ".json", ".yaml", ".yml", ".txt", ".md", ".csv", ".tsv"}
    artifacts = []
    total = 0
    for root, dirs, files in os.walk(paths.work, followlinks=False):
        dirs[:] = [name for name in dirs if name not in {"draft", "input"}]
        for name in files:
            source = Path(root) / name
            if source.is_symlink() or not source.is_file():
                continue
            suffix = source.suffix.lower()
            if suffix not in allowed:
                continue
            rel = source.relative_to(paths.work).as_posix()
            stat = source.stat()
            total += stat.st_size
            if (
                total > settings.DNALINUX_FIGURES_MAX_OUTPUT_BYTES
                or len(artifacts) >= settings.DNALINUX_FIGURES_MAX_OUTPUT_FILES
            ):
                raise SandboxError("Output exceeds the import quota.")
            with source.open("rb") as handle:
                head = handle.read(16)
            if suffix == ".png" and head[:8] != b"\x89PNG\r\n\x1a\n":
                continue
            if suffix == ".pdf" and not head.startswith(b"%PDF-"):
                continue
            target = imported_root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            os.chmod(target, 0o600)
            digest = hashlib.sha256()
            with target.open("rb") as copied:
                while True:
                    chunk = copied.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
            artifacts.append(
                {
                    "path": rel,
                    "size_bytes": stat.st_size,
                    "sha256": digest.hexdigest(),
                    "format": suffix.lstrip("."),
                }
            )
    return sorted(artifacts, key=lambda item: item["path"])
