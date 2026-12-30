import logging
from concurrent.futures import ThreadPoolExecutor

import httpx
import yaml
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

_ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def hub_digest(repository: str, reference: str) -> str | None:
    """Digest Docker Hub has for a tag or digest now, or None if it is gone."""
    name = repository if "/" in repository else f"library/{repository}"
    with httpx.Client(timeout=20) as client:
        token = client.get(
            "https://auth.docker.io/token",
            params={
                "service": "registry.docker.io",
                "scope": f"repository:{name}:pull",
            },
        )
        token.raise_for_status()
        response = client.head(
            f"https://registry-1.docker.io/v2/{name}/manifests/{reference}",
            headers={
                "Authorization": f"Bearer {token.json()['token']}",
                "Accept": _ACCEPT,
            },
        )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.headers["Docker-Content-Digest"]


def pinned_images() -> list[tuple[str, str, str]]:
    with open(settings.DNALINUX_CATALOG_PATH, encoding="utf-8") as handle:
        catalog = yaml.safe_load(handle)
    images = {
        (version["image"], str(version["tag"]), version["digest"])
        for tool in catalog["tools"]
        for version in tool.get("versions", [])
        if version.get("digest")
    }
    if settings.DNALINUX_FIGURES_DIGEST:
        images.add(
            (
                settings.DNALINUX_FIGURES_IMAGE.removeprefix("docker.io/"),
                settings.DNALINUX_FIGURES_TAG,
                settings.DNALINUX_FIGURES_DIGEST,
            )
        )
    return sorted(images)


class Command(BaseCommand):
    help = "Compare the pinned image digests with Docker Hub. Changes nothing."

    def handle(self, *args, **options):
        logging.getLogger("httpx").setLevel(logging.WARNING)
        images = pinned_images()
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(self._check, images))
        problems = 0
        for (repository, tag, _), (message, is_problem) in zip(images, results):
            problems += is_problem
            self.stdout.write(f"{repository}:{tag}  {message}")
        if problems:
            raise CommandError(f"{problems} image(s) cannot be downloaded or checked.")

    @staticmethod
    def _check(image: tuple[str, str, str]) -> tuple[str, bool]:
        repository, tag, digest = image
        try:
            latest = hub_digest(repository, tag)
            if latest == digest:
                return "up to date", False
            available = hub_digest(repository, digest) is not None
        except httpx.HTTPError as exc:
            return f"could not check: {exc}", True
        moved = f"tag now points to {latest}" if latest else "tag is gone"
        if not available:
            return f"PINNED IMAGE IS GONE from Docker Hub; {moved}", True
        return f"{moved}; still using {digest}", False
