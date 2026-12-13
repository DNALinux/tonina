from django.contrib import admin

from .models import Conversation, Message


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("id", "role", "status", "model", "created_at")
    fields = ("id", "role", "status", "content", "model", "created_at")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("title", "workspace", "updated_at")
    search_fields = ("title", "workspace__name")
    readonly_fields = ("id", "hermes_session_id", "created_at", "updated_at")
    inlines = [MessageInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("role", "status", "conversation", "created_at")
    list_filter = ("role", "status")
    search_fields = ("content",)
    readonly_fields = ("id", "created_at", "updated_at")
