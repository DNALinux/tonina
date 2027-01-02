from functools import partial

from django.db.models import Count, IntegerField, OuterRef, Q, Subquery
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.workspaces.services import workspace_for_user

from .export import export_conversation_pdf
from .export_markdown import (
    export_conversation_markdown,
    export_conversation_markdown_zip,
)
from .models import Conversation, Message
from .serializers import (
    ConversationCreateSerializer,
    ConversationRenameSerializer,
    ConversationSerializer,
    MessageSerializer,
    SendMessageSerializer,
)
from .services import ChatBusy, send_message_sync


def _conversation_for(workspace, conversation_id) -> Conversation:
    return get_object_or_404(Conversation, pk=conversation_id, workspace=workspace)


def _conversations(workspace, query: str):
    message_count = (
        Message.objects.filter(conversation=OuterRef("pk"))
        .values("conversation")
        .annotate(total=Count("id"))
        .values("total")
    )
    queryset = Conversation.objects.filter(workspace=workspace).annotate(
        message_count_annotated=Subquery(message_count, output_field=IntegerField())
    )
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) | Q(messages__content__icontains=query)
        ).distinct()
    return queryset


class ConversationListCreateView(APIView):
    def get(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        query = request.query_params.get("q", "").strip()
        return Response(
            ConversationSerializer(_conversations(workspace, query), many=True).data
        )

    def post(self, request, workspace_id):
        workspace = workspace_for_user(request.user, workspace_id)
        serializer = ConversationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        conversation = Conversation.objects.create(
            workspace=workspace,
            title=serializer.validated_data.get("title", "").strip(),
        )
        return Response(
            ConversationSerializer(conversation).data, status=status.HTTP_201_CREATED
        )


class ConversationDetailView(APIView):
    def get(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        conversation = _conversations(workspace, "").get(pk=conversation.pk)
        return Response(ConversationSerializer(conversation).data)

    def patch(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        serializer = ConversationRenameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        conversation.title = serializer.validated_data["title"]
        conversation.save(update_fields=["title", "updated_at"])
        return Response(ConversationSerializer(conversation).data)

    def delete(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        conversation.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ConversationMessagesView(APIView):
    def get(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        try:
            limit = min(max(int(request.query_params.get("limit", 200)), 1), 500)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except ValueError:
            return Response(
                {"error": {"code": "invalid_params", "message": "limit/offset must be integers."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        messages = conversation.messages.order_by("created_at", "id")[
            offset : offset + limit
        ]
        return Response(MessageSerializer(messages, many=True).data)

    def post(self, request, workspace_id, conversation_id):
        """REST fallback for one complete turn (the UI uses WebSockets)."""
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        serializer = SendMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return _run_turn_response(
            conversation, request.user, serializer.validated_data["content"], False
        )


class ConversationExportView(APIView):
    """Export one conversation as Markdown or PDF.

    The short PDF leaves out the scripts of the tools. The zip has the Markdown
    file and the images.
    """

    EXPORTERS = {
        "pdf": export_conversation_pdf,
        "pdf-short": partial(export_conversation_pdf, short=True),
        "markdown": export_conversation_markdown,
        "markdown-zip": export_conversation_markdown_zip,
    }

    def get(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        export_format = request.query_params.get("export_format", "pdf").strip().lower()
        exporter = self.EXPORTERS.get(export_format)
        if exporter is None:
            supported = ", ".join(sorted(self.EXPORTERS))
            return Response(
                {
                    "error": {
                        "code": "unsupported_format",
                        "message": (
                            f"Unsupported export format {export_format!r}. "
                            f"Supported formats: {supported}."
                        ),
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        content, content_type, filename = exporter(conversation)
        response = HttpResponse(content, content_type=content_type)
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["Cache-Control"] = "no-store"
        return response


class RegenerateView(APIView):
    def post(self, request, workspace_id, conversation_id):
        workspace = workspace_for_user(request.user, workspace_id)
        conversation = _conversation_for(workspace, conversation_id)
        return _run_turn_response(conversation, request.user, None, True)


def _run_turn_response(conversation, user, content, regenerate):
    try:
        ctx, final = send_message_sync(
            conversation.id, user.id, content, regenerate
        )
    except ChatBusy as exc:
        return Response(
            {"error": {"code": "chat_busy", "message": str(exc)}},
            status=status.HTTP_409_CONFLICT,
        )
    return Response(
        {
            "conversation": {"id": str(conversation.id), "title": ctx["title"]},
            "user_message": ctx["user_message"],
            "assistant_message": (final or {}).get("message"),
            "turn_status": (final or {}).get("type", "error"),
            "error": (final or {}).get("error"),
        }
    )
