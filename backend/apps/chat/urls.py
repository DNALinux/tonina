from django.urls import path

from .views import (
    ConversationDetailView,
    ConversationExportView,
    ConversationListCreateView,
    ConversationMessagesView,
    RegenerateView,
)

urlpatterns = [
    path("", ConversationListCreateView.as_view(), name="conversation-list"),
    path(
        "<uuid:conversation_id>/",
        ConversationDetailView.as_view(),
        name="conversation-detail",
    ),
    path(
        "<uuid:conversation_id>/messages/",
        ConversationMessagesView.as_view(),
        name="conversation-messages",
    ),
    path(
        "<uuid:conversation_id>/export/",
        ConversationExportView.as_view(),
        name="conversation-export",
    ),
    path(
        "<uuid:conversation_id>/regenerate/",
        RegenerateView.as_view(),
        name="conversation-regenerate",
    ),
]
