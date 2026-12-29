from .models import ToolVersion


def current_revision() -> str:
    version = ToolVersion.objects.order_by("-updated_at").first()
    return version.catalog_revision if version else ""


def current_versions():
    """Runnable versions of the current catalog.

    Older revisions stay in the database for plan and run provenance only.
    """
    queryset = ToolVersion.objects.filter(
        support_status=ToolVersion.SupportStatus.AVAILABLE
    ).select_related("tool")
    revision = current_revision()
    return queryset.filter(catalog_revision=revision) if revision else queryset
