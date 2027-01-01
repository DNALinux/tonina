"""Seed a deterministic E2E user/workspace/files/conversation/plan."""
import json
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model

from apps.catalogs.services import select as select_catalogs
from apps.chat.models import Conversation
from apps.files.services import register_file
from apps.runs.plan_builder import create_plan
from apps.tool_catalog.models import ToolVersion
from apps.workspaces.models import Workspace
from apps.workspaces.services import create_workspace, delete_workspace

U = get_user_model()
user = U.objects.filter(username="e2e").first()
if user:
    for workspace in Workspace.objects.filter(owner=user):
        delete_workspace(workspace)
    user.delete()

user = U.objects.create_user("e2e", password="e2e-pass-123")
select_catalogs(user, None)  # every catalog; new users start with fewer
workspace = create_workspace(user, "E2E Workspace")
root = settings.DNALINUX_WORKSPACE_ROOT / workspace.directory_name
(root / "data").mkdir(parents=True, exist_ok=True)
(root / "data" / "r1.fastq").write_text("@r1\nACGTACGT\n+\nIIIIIIII\n")
(root / "data" / "r2.fastq").write_text("@r2\nACGTACGT\n+\nIIIIIIII\n")
f1 = register_file(workspace, "data/r1.fastq")
f2 = register_file(workspace, "data/r2.fastq")
fastqc = ToolVersion.objects.get(tool__slug="fastqc", version="0.13.0")
runs_conversation = Conversation.objects.create(workspace=workspace, title="E2E Runs")
reply_plan = create_plan(
    workspace,
    user,
    {
        "goal": "E2E reply plan",
        "steps": [
            {
                "id": "qc",
                "tool_version_id": str(fastqc.id),
                "inputs": {"reads": [{"file_id": str(f1.id)}]},
            }
        ],
    },
    conversation=runs_conversation,
)
conversation = Conversation.objects.create(workspace=workspace, title="E2E Chat")
plan = create_plan(
    workspace,
    user,
    {
        "goal": "E2E FastQC plan",
        "steps": [
            {
                "id": "qc",
                "tool_version_id": str(fastqc.id),
                "parameters": {"threads": 1},
                "inputs": {
                    "reads": [{"file_id": str(f1.id)}, {"file_id": str(f2.id)}]
                },
            }
        ],
    },
    conversation=conversation,
)

Path("/tmp/dnalinux-e2e/ids.json").write_text(
    json.dumps(
        {
            "username": "e2e",
            "password": "e2e-pass-123",
            "workspace_id": str(workspace.id),
            "conversation_id": str(conversation.id),
            "plan_id": str(plan.id),
            "reply_plan_id": str(reply_plan.id),
            "file_ids": [str(f1.id), str(f2.id)],
        },
        indent=2,
    )
)
print("E2E seed complete")
