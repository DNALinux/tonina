"""Rootless Podman client.

All execution uses argv arrays (never shell strings). The browser, Hermes, and
containers never receive the Podman socket. Mounts are workspace-only and the
network is off by default.
"""
import json
import platform
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from .paths import resolve_workspace_path


class PodmanError(Exception):
    pass


class ImageArchitectureError(PodmanError):
    """The image on disk was built for another processor type."""


@dataclass
class ContainerResult:
    exit_code: int
    container_name: str
    log: str = ""
    timed_out: bool = False


_ARCH_MAP = {"aarch64": "arm64", "x86_64": "amd64", "armv7l": "arm"}


def _qualify_image_ref(ref: str) -> str:
    """Fully qualify short image names so Podman never needs a search list.

    Catalog entries use Docker Hub references such as ``dnalinux/fastqc:tag``
    and ``python:3.12-slim``. Podman refuses unqualified short names when no
    unqualified-search-registries are configured, so resolve them explicitly.
    """
    name = ref.split("@", 1)[0]
    first = name.split("/", 1)[0]
    if "/" in name and ("." in first or ":" in first or first == "localhost"):
        return ref
    if "/" in name:
        return f"docker.io/{ref}"
    return f"docker.io/library/{ref}"


# Entrypoints that only set things up and then exec the command they are given.
_LAUNCHERS = {"tini", "dumb-init", "catatonit", "docker-init"}


def _is_launcher(entrypoint: list[str]) -> bool:
    program = Path(entrypoint[0]).name
    return program in _LAUNCHERS or program.endswith(".sh")


def _apply_entrypoint(
    entrypoint: list[str], argv: list[str]
) -> tuple[list[str], list[str]]:
    """Fit a complete command to an image, with or without an ENTRYPOINT.

    ``argv`` always starts with the program name. Returns the extra
    ``podman run`` options and the arguments to place after the image:

    * no ENTRYPOINT, or a launcher such as ``tini --``: argv is unchanged;
    * ENTRYPOINT is the program argv starts with (``["samtools"]``): it is
      used, so the program name is not repeated;
    * ENTRYPOINT is another program (``sh`` in the samtools image): it is
      overridden with the requested one.
    """
    if not entrypoint or not argv or _is_launcher(entrypoint):
        return [], list(argv)
    size = len(entrypoint)
    same_program = argv[0] in (entrypoint[0], Path(entrypoint[0]).name)
    if same_program and argv[1:size] == entrypoint[1:]:
        return [], list(argv[size:])
    return ["--entrypoint", argv[0]], list(argv[1:])


def ensure_image(client: "PodmanClient", ref: str) -> None:
    """Have the image on disk in the version for this host, pulling if needed.

    One digest covers every processor type, so a copy pulled for another one
    (``--platform``) also matches it. Pulling again adds the right version and
    leaves that copy in place.
    """
    if client.image_exists(ref):
        try:
            client.verify_architecture(ref)
            return
        except ImageArchitectureError:
            pass
    client.pull(ref)
    client.verify_architecture(ref)


@dataclass(frozen=True)
class LocalImage:
    """An image on disk. One pulled by digest is named ``repository@digest``."""

    names: frozenset[str]
    digests: frozenset[str]
    size: int


class PodmanClient:
    def __init__(self, binary: str | None = None):
        self.binary = binary or settings.DNALINUX_PODMAN_BINARY

    @staticmethod
    def qualify_image_ref(ref: str) -> str:
        """Public image-reference qualification for isolated job builders."""
        return _qualify_image_ref(ref)

    # --- introspection ----------------------------------------------------

    def version(self) -> str:
        result = self._run([self.binary, "--version"], timeout=15)
        if result.returncode != 0:
            raise PodmanError(result.stderr.strip() or "podman --version failed")
        return result.stdout.strip()

    def image_exists(self, ref: str) -> bool:
        ref = _qualify_image_ref(ref)
        result = self._run([self.binary, "image", "exists", ref], timeout=30)
        return result.returncode == 0

    def list_images(self) -> list[LocalImage]:
        """Return every image on disk that has a name."""
        result = self._run([self.binary, "images", "--format", "json"], timeout=60)
        if result.returncode != 0:
            raise PodmanError(result.stderr.strip() or "podman images failed")
        try:
            payload = json.loads(result.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise PodmanError(f"Invalid podman images output: {exc}") from exc
        return [
            LocalImage(
                names=frozenset(image["Names"]),
                digests=frozenset(image.get("RepoDigests") or []),
                size=int(image.get("Size") or 0),
            )
            for image in payload or []
            if image.get("Names")
        ]

    def remove_image(self, ref: str) -> None:
        """Remove one image name; the image goes with its last name.

        Podman refuses while a container uses it.
        """
        ref = _qualify_image_ref(ref)
        result = self._run([self.binary, "image", "rm", ref], timeout=300)
        if result.returncode != 0:
            raise PodmanError(result.stderr.strip() or f"Could not remove {ref}")

    def inspect_image(self, ref: str) -> dict:
        ref = _qualify_image_ref(ref)
        result = self._run(
            [self.binary, "image", "inspect", ref, "--format", "json"], timeout=60
        )
        if result.returncode != 0:
            raise PodmanError(result.stderr.strip() or f"Image not found: {ref}")
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise PodmanError(f"Invalid podman inspect output: {exc}") from exc
        if not payload:
            raise PodmanError(f"Image not found: {ref}")
        return payload[0]

    def image_entrypoint(self, ref: str) -> list[str]:
        """Return the image's ENTRYPOINT, or an empty list when it has none."""
        config = self.inspect_image(ref).get("Config") or {}
        return list(config.get("Entrypoint") or [])

    def pull(self, ref: str) -> dict:
        ref = _qualify_image_ref(ref)
        result = self._run([self.binary, "pull", ref], timeout=1800)
        if result.returncode != 0:
            raise PodmanError(result.stderr.strip() or f"Could not pull {ref}")
        return self.inspect_image(ref)

    def resolve_digests(self, ref: str) -> list[str]:
        """Return every repository digest Podman recorded for the image.

        Pulled multi-arch images record both the index digest and the
        platform manifest digest; their order is not guaranteed.
        """
        info = self.inspect_image(ref)
        digests = info.get("RepoDigests") or []
        if not digests:
            raise PodmanError(f"No repository digest recorded for {ref}")
        return [entry.split("@", 1)[-1] for entry in digests]

    def resolve_digest(self, ref: str) -> str:
        return self.resolve_digests(ref)[0]

    def verify_architecture(self, ref: str) -> str:
        info = self.inspect_image(ref)
        architecture = info.get("Architecture") or "unknown"
        host = _ARCH_MAP.get(platform.machine(), platform.machine())
        if architecture != host:
            raise ImageArchitectureError(
                f"Image {ref} is {architecture}, host is {host}."
            )
        return architecture

    def inspect_container(self, name: str) -> dict | None:
        result = self._run(
            [self.binary, "inspect", name, "--format", "json"], timeout=30
        )
        if result.returncode != 0:
            return None
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            return None
        return payload[0] if payload else None

    # --- execution --------------------------------------------------------

    def run_container(
        self,
        *,
        name: str,
        image: str,
        argv: list[str],
        host_workspace: Path,
        memory_gb: float,
        cpus: float,
        wall_time_seconds: int,
        network: bool = False,
        stdout_rel: str | None = None,
        workspace=None,
        on_log=None,
        log_limit: int | None = None,
        mount_point: str = "/workspace",
        mount_subdir: str = "",
        env: dict[str, str] | None = None,
    ) -> ContainerResult:
        if workspace is None:
            raise PodmanError("workspace is required to resolve outputs.")
        if not mount_point.startswith("/") or ".." in Path(mount_point).parts:
            raise PodmanError(f"Invalid container mount point: {mount_point!r}")
        mount_host = host_workspace
        if mount_subdir:
            subdir = Path(mount_subdir)
            if subdir.is_absolute() or ".." in subdir.parts:
                raise PodmanError(f"Invalid container mount subdir: {mount_subdir!r}")
            mount_host = host_workspace / subdir
        if not mount_host.is_dir():
            raise PodmanError(f"Container mount source does not exist: {mount_host}")
        entrypoint_options, container_args = _apply_entrypoint(
            self.image_entrypoint(image), argv
        )
        command = [
            self.binary,
            "run",
            "--name",
            name,
            "--init",
            "--userns=keep-id",
            "--workdir",
            mount_point,
            "--volume",
            f"{mount_host}:{mount_point}:rw",
            "--memory",
            f"{memory_gb}g",
            "--cpus",
            str(cpus),
            "--pids-limit",
            str(settings.DNALINUX_CONTAINER_PIDS_LIMIT),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--tmpfs",
            "/tmp:rw,size=512m",
            "--network",
            "slirp4netns" if network else "none",
        ]
        for key, value in sorted((env or {}).items()):
            command.extend(["--env", f"{key}={value}"])
        command.extend(entrypoint_options)
        command.extend([_qualify_image_ref(image), *container_args])

        stdout_handle = None
        if stdout_rel:
            _, target = resolve_workspace_path(workspace, stdout_rel, allow_empty=False)
            target.parent.mkdir(parents=True, exist_ok=True)
            stdout_handle = open(target, "wb")

        collected: list[str] = []
        limit = log_limit if log_limit is not None else settings.DNALINUX_LOG_TAIL_BYTES

        def emit(line: str):
            if not line:
                return
            collected.append(line)
            size = sum(len(item) for item in collected)
            while size > limit and collected:
                size -= len(collected.pop(0))
            if on_log is not None:
                on_log(line)

        timed_out = False
        try:
            if stdout_handle is not None:
                process = subprocess.Popen(
                    command,
                    stdout=stdout_handle,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                )
                assert process.stderr is not None
                stream = process.stderr
            else:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                assert process.stdout is not None
                stream = process.stdout

            try:
                for line in stream:
                    emit(line.rstrip("\n"))
                process.wait(timeout=wall_time_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                self.stop(name)
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                emit(f"Wall-time limit of {wall_time_seconds}s exceeded; container stopped.")
        finally:
            if stdout_handle is not None:
                stdout_handle.close()

        return ContainerResult(
            exit_code=process.returncode if process.returncode is not None else -1,
            container_name=name,
            log="\n".join(collected),
            timed_out=timed_out,
        )

    def run_check(
        self,
        *,
        image: str,
        argv: list[str],
        host_workspace: Path,
        workspace,
        wall_time_seconds: int = 300,
        mount_point: str = "/workspace",
        mount_subdir: str = "",
        env: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        result = self.run_container(
            name=f"dnalinux-check-{uuid.uuid4().hex[:16]}",
            image=image,
            argv=argv,
            host_workspace=host_workspace,
            memory_gb=1,
            cpus=1,
            wall_time_seconds=wall_time_seconds,
            network=False,
            workspace=workspace,
            mount_point=mount_point,
            mount_subdir=mount_subdir,
            env=env,
        )
        self.remove(result.container_name)
        return result.exit_code, result.log

    def stop(self, name: str) -> None:
        self._run([self.binary, "stop", "-t", "10", name], timeout=30)

    def remove(self, name: str) -> None:
        self._run([self.binary, "rm", "-f", name], timeout=30)

    # --- internals --------------------------------------------------------

    def _run(self, command: list[str], timeout: int):
        try:
            return subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise PodmanError(f"Podman binary not found: {self.binary}") from exc
        except subprocess.TimeoutExpired as exc:
            raise PodmanError(f"Command timed out: {' '.join(command[:3])}") from exc
