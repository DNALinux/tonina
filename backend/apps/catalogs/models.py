import uuid

from django.conf import settings
from django.db import models


class Catalog(models.Model):
    """A user's own selection of skills (by name) and tools (by slug)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="catalogs"
    )
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True, default="")
    skills = models.JSONField(default=list, blank=True)
    tools = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "name"], name="unique_catalog_name_per_owner"
            )
        ]

    def __str__(self) -> str:  # pragma: no cover
        return self.name


class CatalogSelection(models.Model):
    """The catalogs a user has turned on. No row means the default catalog.

    Keys are starter catalog slugs or the UUIDs of the user's own catalogs, or
    only "*" when the user chose Everything.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="catalog_selection",
    )
    keys = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)
