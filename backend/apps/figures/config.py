from dataclasses import dataclass

from django.conf import settings


class FigureError(Exception):
    """Base error for authored figure workflows."""


class FigureDisabled(FigureError):
    """The deployment has not opted into generated-code figure rendering."""


class FigureConfigError(FigureError):
    """The pinned BioFigure runtime is not configured."""


@dataclass(frozen=True)
class FigureRuntime:
    image_repository: str
    image_tag: str
    image_digest: str

    @property
    def image_ref(self) -> str:
        return f"{self.image_repository}:{self.image_tag}"


def runtime_config() -> FigureRuntime:
    if not settings.DNALINUX_FIGURES_ENABLED:
        raise FigureDisabled(
            "Authored figure workflows are disabled by the deployment."
        )
    digest = (settings.DNALINUX_FIGURES_DIGEST or "").strip()
    if not digest.startswith("sha256:"):
        raise FigureConfigError(
            "DNALINUX_FIGURES_DIGEST must pin the BioFigure image by sha256 digest."
        )
    return FigureRuntime(
        image_repository=settings.DNALINUX_FIGURES_IMAGE,
        image_tag=settings.DNALINUX_FIGURES_TAG,
        image_digest=digest,
    )


def limits() -> dict:
    return {
        "memory_gb": float(settings.DNALINUX_FIGURES_MEMORY_GB),
        "cpus": float(settings.DNALINUX_FIGURES_CPUS),
        "wall_time_seconds": int(settings.DNALINUX_FIGURES_WALL_TIME_SECONDS),
    }


def ensure_enabled() -> None:
    if not settings.DNALINUX_FIGURES_ENABLED:
        raise FigureDisabled(
            "Authored figure workflows are disabled by the deployment."
        )
