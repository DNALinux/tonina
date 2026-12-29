import json

from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils.text import slugify
from rest_framework import status
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from services.podman import PodmanError

from . import images, services
from .models import Catalog
from .serializers import (
    CatalogImportSerializer,
    CatalogSerializer,
    RemoveImagesSerializer,
    SelectionSerializer,
)

MAX_IMPORT_BYTES = 64 * 1024


def _error(code: str, message: str, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({"error": {"code": code, "message": message}}, status=http_status)


def _invalid(serializer):
    """First validation problem as one readable sentence."""
    field, problem = next(iter(serializer.errors.items()))
    while isinstance(problem, (list, dict)):
        problem = next(iter(problem.values() if isinstance(problem, dict) else problem))
    prefix = "" if field == "non_field_errors" else f"{field}: "
    return _error("invalid_catalog", f"{prefix}{problem}")


def _overview(user) -> dict:
    keys = services.selected_keys(user)
    allowed = services.allowed_for(user)

    def data(catalog):
        return {
            "key": catalog.key,
            "name": catalog.name,
            "description": catalog.description,
            "skills": catalog.skills,
            "tools": catalog.tools,
            "builtin": catalog.builtin,
        }

    return {
        "everything": keys is None,
        "selected": keys or [],
        "allowed_tools": None if allowed.tools is None else sorted(allowed.tools),
        "core": data(services.core_catalog()),
        "catalogs": [data(catalog) for catalog in services.catalogs_for(user)],
    }


def _find(user, key: str) -> services.CatalogInfo:
    for catalog in services.catalogs_for(user):
        if catalog.key == key:
            return catalog
    raise Http404("Catalog not found.")


def _name_taken(user, name: str, exclude: str = "") -> bool:
    return any(
        catalog.name.lower() == name.lower() and catalog.key != exclude
        for catalog in services.catalogs_for(user)
    )


class CatalogListView(APIView):
    def get(self, request):
        return Response(_overview(request.user))

    def post(self, request):
        return _save(request, Catalog(owner=request.user))


class CatalogDetailView(APIView):
    def _catalog(self, request, catalog_id):
        return get_object_or_404(Catalog, pk=catalog_id, owner=request.user)

    def put(self, request, catalog_id):
        return _save(request, self._catalog(request, catalog_id))

    def delete(self, request, catalog_id):
        try:
            services.delete_catalog(self._catalog(request, catalog_id))
        except services.CatalogError as exc:
            return _error("catalog_in_use", str(exc), status.HTTP_409_CONFLICT)
        return Response(status=status.HTTP_204_NO_CONTENT)


def _save(request, catalog: Catalog):
    serializer = CatalogSerializer(data=request.data)
    if not serializer.is_valid():
        return _invalid(serializer)
    data = serializer.validated_data
    created = catalog._state.adding
    if _name_taken(request.user, data["name"], "" if created else str(catalog.pk)):
        return _error("name_taken", f"There is already a catalog named {data['name']!r}.")
    skills, tools, missing = services.split_known(data["skills"], data["tools"])
    unknown = missing["skills"] + missing["tools"]
    if unknown:
        return _error("unknown_items", f"Not on this server: {', '.join(unknown)}.")
    catalog.name = data["name"]
    catalog.description = data["description"]
    catalog.skills, catalog.tools = skills, tools
    catalog.save()
    return Response(
        {"key": str(catalog.pk)},
        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
    )


class CatalogItemsView(APIView):
    """Every skill and tool that can go in a catalog."""

    def get(self, request):
        return Response(services.available_items())


class SelectionView(APIView):
    def put(self, request):
        serializer = SelectionSerializer(data=request.data)
        if not serializer.is_valid():
            return _invalid(serializer)
        data = serializer.validated_data
        try:
            services.select(
                request.user, None if data["everything"] else data["selected"]
            )
        except services.CatalogError as exc:
            return _error("invalid_selection", str(exc))
        return Response(_overview(request.user))


class CatalogExportView(APIView):
    def get(self, request, key):
        catalog = _find(request.user, key)
        response = HttpResponse(
            json.dumps(services.export_catalog(catalog), indent=2, ensure_ascii=False),
            content_type="application/json",
        )
        name = slugify(catalog.name) or "catalog"
        response["Content-Disposition"] = (
            f'attachment; filename="{name}.tonina-catalog.json"'
        )
        return response


class CatalogImportView(APIView):
    """Create a catalog from an exported file. The file is untrusted data."""

    def post(self, request):
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_IMPORT_BYTES:
            return _error("file_too_large", "This file is too large to be a catalog.")
        if not isinstance(request.data, dict):
            return _error("invalid_catalog", "This is not a Tonina catalog file.")
        serializer = CatalogImportSerializer(data=request.data)
        if "format" not in request.data:
            return _error("invalid_catalog", "This is not a Tonina catalog file.")
        if not serializer.is_valid():
            return _invalid(serializer)
        data = serializer.validated_data
        skills, tools, missing = services.split_known(data["skills"], data["tools"])
        if not skills and not tools:
            return _error(
                "nothing_to_import",
                "This server has none of the skills or tools in that catalog.",
            )
        catalog = Catalog.objects.create(
            owner=request.user,
            name=services.free_name(request.user, data["name"]),
            description=data["description"],
            skills=skills,
            tools=tools,
        )
        return Response(
            {"key": str(catalog.pk), "name": catalog.name, "missing": missing},
            status=status.HTTP_201_CREATED,
        )


class ImagesView(APIView):
    """Tool images on this server. Only admins may remove them."""

    def get_permissions(self):
        return [IsAdminUser() if self.request.method == "DELETE" else IsAuthenticated()]

    def get(self, request):
        try:
            report = images.image_report()
        except PodmanError as exc:
            return _error("podman_error", str(exc)[:500], status.HTTP_502_BAD_GATEWAY)
        return Response({"images": report, "can_remove": request.user.is_staff})

    def delete(self, request):
        serializer = RemoveImagesSerializer(data=request.data)
        if not serializer.is_valid():
            return _invalid(serializer)
        try:
            return Response(images.remove_images(serializer.validated_data["refs"]))
        except services.CatalogError as exc:
            return _error("image_in_use", str(exc), status.HTTP_409_CONFLICT)
        except PodmanError as exc:
            return _error("podman_error", str(exc)[:500], status.HTTP_502_BAD_GATEWAY)


class DownloadImagesView(APIView):
    """Download a catalog's images now instead of on first use."""

    def post(self, request, key):
        tools = set(_find(request.user, key).tools)
        try:
            queued = images.download_images(tools)
        except PodmanError as exc:
            return _error("podman_error", str(exc)[:500], status.HTTP_502_BAD_GATEWAY)
        return Response({"queued": queued}, status=status.HTTP_202_ACCEPTED)
