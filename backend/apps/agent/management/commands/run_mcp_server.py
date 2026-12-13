import logging
import sys

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.agent.mcp_server import serve
from apps.workspaces.models import Workspace


class Command(BaseCommand):
    help = "Run the DNALinux MCP server over stdio for Hermes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--user-id",
            default=None,
            help="DNALinux user id the MCP server acts as (or DNALINUX_MCP_USER_ID).",
        )
        parser.add_argument(
            "--workspace-id",
            default=None,
            help="Default workspace UUID (or DNALINUX_MCP_WORKSPACE_ID).",
        )

    def handle(self, *args, **options):
        # stdout is the MCP protocol stream; diagnostics go to stderr only.
        logging.basicConfig(stream=sys.stderr, level=logging.INFO)

        raw_user_id = options.get("user_id") or settings.DNALINUX_MCP_USER_ID
        if not raw_user_id:
            raise CommandError(
                "A user id is required (--user-id or DNALINUX_MCP_USER_ID)."
            )
        try:
            user_id = int(raw_user_id)
        except (TypeError, ValueError) as exc:
            raise CommandError("user id must be an integer.") from exc
        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if user is None:
            raise CommandError(f"Active user {user_id} was not found.")

        workspace_id = options.get("workspace_id") or settings.DNALINUX_MCP_WORKSPACE_ID
        workspace_id = workspace_id or None
        if workspace_id:
            if not Workspace.objects.filter(pk=workspace_id, owner=user).exists():
                raise CommandError(
                    "The configured workspace does not belong to the MCP user."
                )

        serve(user, workspace_id)
