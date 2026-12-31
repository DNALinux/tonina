from django.db import transaction
from django.shortcuts import get_object_or_404

from services.paths import delete_workspace_tree, ensure_workspace_layout

from .models import Workspace, default_workspace_settings


def workspace_for_user(user, workspace_id) -> Workspace:
    return get_object_or_404(Workspace, pk=workspace_id, owner=user)


def replies_after_runs(workspace: Workspace) -> bool:
    """Whether the assistant replies in the chat when a run ends. On by default."""
    return bool((workspace.settings or {}).get("reply_after_runs", True))


def create_workspace(owner, name: str, settings_data: dict | None = None, make_default=False):
    with transaction.atomic():
        is_first = not Workspace.objects.filter(owner=owner).exists()
        workspace = Workspace.objects.create(
            owner=owner,
            name=name.strip(),
            settings={**default_workspace_settings(), **(settings_data or {})},
            is_default=False,
        )
        if make_default or is_first:
            _set_default(owner, workspace)
        ensure_workspace_layout(workspace)
    return workspace


def set_default_workspace(owner, workspace: Workspace) -> Workspace:
    with transaction.atomic():
        _set_default(owner, workspace)
    return workspace


def _set_default(owner, workspace: Workspace) -> None:
    Workspace.objects.filter(owner=owner, is_default=True).exclude(pk=workspace.pk).update(
        is_default=False
    )
    if not workspace.is_default:
        workspace.is_default = True
        workspace.save(update_fields=["is_default", "updated_at"])


def delete_workspace(workspace: Workspace) -> None:
    owner = workspace.owner
    was_default = workspace.is_default
    with transaction.atomic():
        delete_workspace_tree(workspace)
        workspace.delete()
        if was_default:
            replacement = Workspace.objects.filter(owner=owner).order_by("created_at").first()
            if replacement is not None:
                replacement.is_default = True
                replacement.save(update_fields=["is_default", "updated_at"])
