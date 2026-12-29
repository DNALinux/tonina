from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.runs.urls import plan_urlpatterns, run_urlpatterns
from apps.system.views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health", health, name="health"),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/workspaces/", include("apps.workspaces.urls")),
    path("api/v1/inference/", include("apps.inference.urls")),
    path("api/v1/tools/", include("apps.tool_catalog.urls")),
    path("api/v1/catalogs/", include("apps.catalogs.urls")),
    path("api/v1/plans/", include((plan_urlpatterns, "plans"))),
    path("api/v1/runs/", include((run_urlpatterns, "runs"))),
    path("api/v1/figures/", include("apps.figures.urls")),
    path("api/v1/s3/", include("apps.s3.urls")),
    path("api/v1/system/", include("apps.system.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]
