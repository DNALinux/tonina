from django.urls import path

from . import views

urlpatterns = [
    path("", views.CatalogListView.as_view(), name="catalog-list"),
    path("items/", views.CatalogItemsView.as_view(), name="catalog-items"),
    path("selection/", views.SelectionView.as_view(), name="catalog-selection"),
    path("import/", views.CatalogImportView.as_view(), name="catalog-import"),
    path("images/", views.ImagesView.as_view(), name="catalog-images"),
    path("<uuid:catalog_id>/", views.CatalogDetailView.as_view(), name="catalog-detail"),
    path("<str:key>/export/", views.CatalogExportView.as_view(), name="catalog-export"),
    path(
        "<str:key>/download-images/",
        views.DownloadImagesView.as_view(),
        name="catalog-download-images",
    ),
]
