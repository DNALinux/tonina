from django.contrib import admin

from .models import Catalog, CatalogSelection


@admin.register(Catalog)
class CatalogAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "updated_at")


@admin.register(CatalogSelection)
class CatalogSelectionAdmin(admin.ModelAdmin):
    list_display = ("user", "keys", "updated_at")
