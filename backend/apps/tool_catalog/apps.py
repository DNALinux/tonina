import logging

from django.apps import AppConfig
from django.db.models.signals import post_migrate

logger = logging.getLogger(__name__)


class ToolCatalogConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tool_catalog"

    def ready(self):
        post_migrate.connect(_load_catalog, sender=self, dispatch_uid="load_tool_catalog")


def _load_catalog(sender, **kwargs):
    from .loader import load_catalog

    try:
        summary = load_catalog()
        logger.info("Tool catalog loaded: %s", summary)
    except Exception:  # noqa: BLE001 - never break migrations; surface in logs
        logger.exception("Could not load the tool catalog")
