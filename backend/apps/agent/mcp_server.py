"""DNALinux MCP server (stdio transport).

This is the single tool surface exposed to Hermes. It runs as the configured
DNALinux user and authorizes every workspace, plan, and run against that user.
It never constructs container arguments and never starts a run; plans require
explicit approval in the web UI.
"""
import json
import logging
import re
import sys
import uuid
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from apps.chat.models import Conversation
from apps.files.services import list_directory, write_text_file
from apps.runs.models import AnalysisPlan, AnalysisRun
from apps.runs.plan_builder import PlanValidationError, create_plan
from apps.tool_catalog.models import ToolVersion
from apps.workspaces.models import Workspace
from services.errors import (
    FileConflict,
    InvalidPath,
    PathNotFound,
    UnsupportedPreview,
    UploadTooLarge,
)
from services.paths import canonical_path, canonical_to_relative
from services.storage import storage

logger = logging.getLogger(__name__)


class ToolError(Exception):
    pass


def _workspace_id(value) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise ToolError("workspace_id must be a UUID.") from exc


def _workspace(user, args, default_workspace_id=None) -> Workspace:
    raw = args.get("workspace_id") or default_workspace_id
    if raw:
        workspace = Workspace.objects.filter(
            pk=_workspace_id(raw), owner=user
        ).first()
        if workspace is None:
            raise ToolError("Workspace not found or not authorized.")
        return workspace
    workspace = (
        Workspace.objects.filter(owner=user, is_default=True).first()
        or Workspace.objects.filter(owner=user).order_by("created_at").first()
    )
    if workspace is None:
        raise ToolError("No workspace is available for this user.")
    return workspace


def _optional_workspace(user, args, default_workspace_id=None):
    if args.get("workspace_id") or default_workspace_id:
        return _workspace(user, args, default_workspace_id)
    try:
        return _workspace(user, args, default_workspace_id)
    except ToolError:
        return None


def _plan(user, args) -> AnalysisPlan:
    plan_id = args.get("plan_id")
    if not plan_id:
        raise ToolError("plan_id is required.")
    try:
        plan_id = uuid.UUID(str(plan_id))
    except (ValueError, TypeError) as exc:
        raise ToolError("plan_id must be a UUID.") from exc
    plan = (
        AnalysisPlan.objects.select_related("workspace")
        .filter(pk=plan_id, workspace__owner=user)
        .first()
    )
    if plan is None:
        raise ToolError("Plan not found or not authorized.")
    workspace_id = args.get("workspace_id")
    if workspace_id and str(plan.workspace_id) != str(workspace_id):
        raise ToolError("The plan does not belong to that workspace.")
    return plan


def _run(user, args) -> AnalysisRun:
    run_id = args.get("run_id")
    if not run_id:
        raise ToolError("run_id is required.")
    try:
        run_id = uuid.UUID(str(run_id))
    except (ValueError, TypeError) as exc:
        raise ToolError("run_id must be a UUID.") from exc
    run = (
        AnalysisRun.objects.select_related("workspace")
        .filter(pk=run_id, workspace__owner=user)
        .first()
    )
    if run is None:
        raise ToolError("Run not found or not authorized.")
    workspace_id = args.get("workspace_id")
    if workspace_id and str(run.workspace_id) != str(workspace_id):
        raise ToolError("The run does not belong to that workspace.")
    return run


# --- tools ----------------------------------------------------------------


def tool_list_files(args, user, default_workspace_id=None):
    workspace = _workspace(user, args, default_workspace_id)
    try:
        rel, entries = list_directory(workspace, args.get("path", ""))
    except (InvalidPath, PathNotFound) as exc:
        raise ToolError(str(exc)) from exc
    serialized = []
    for entry in entries:
        item = dict(entry)
        if item.get("file_id") is not None:
            item["file_id"] = str(item["file_id"])
        if item.get("modified_at") is not None:
            item["modified_at"] = item["modified_at"].isoformat()
        serialized.append(item)
    return {
        "workspace_id": str(workspace.id),
        "path": canonical_path(rel),
        "entries": serialized,
    }


def tool_list_tools(args, user, default_workspace_id=None):
    workspace = _optional_workspace(user, args, default_workspace_id)
    queryset = ToolVersion.objects.filter(
        support_status=ToolVersion.SupportStatus.AVAILABLE
    ).select_related("tool")
    if workspace is not None:
        enabled = (workspace.settings or {}).get("enabled_tool_ids") or []
        if enabled:
            queryset = queryset.filter(id__in=[str(item) for item in enabled])
    tools = [
        {
            "tool_version_id": str(version.id),
            "display": version.display_name,
            "tool_slug": version.tool.slug,
            "category": version.tool.category,
            "version": version.version,
            "support_status": version.support_status,
            "slots": version.slots,
            "output_groups": version.output_groups,
        }
        for version in queryset
    ]
    return {"catalog_revision": _catalog_revision(), "tools": tools}


def _catalog_revision() -> str:
    version = ToolVersion.objects.order_by("-updated_at").first()
    return version.catalog_revision if version else ""


def tool_get_tool(args, user, default_workspace_id=None):
    tool_version_id = args.get("tool_version_id")
    if not tool_version_id:
        raise ToolError("tool_version_id is required.")
    try:
        tool_version_id = uuid.UUID(str(tool_version_id))
    except (ValueError, TypeError) as exc:
        raise ToolError("tool_version_id must be a UUID.") from exc
    version = (
        ToolVersion.objects.select_related("tool")
        .filter(pk=tool_version_id)
        .first()
    )
    if version is None:
        raise ToolError("Tool version not found.")
    return {
        "tool_version_id": str(version.id),
        "display": version.display_name,
        "tool_slug": version.tool.slug,
        "category": version.tool.category,
        "version": version.version,
        "support_status": version.support_status,
        "runnable": version.is_runnable,
        "parameters_schema": version.parameter_schema,
        "slots": version.slots,
        "output_groups": version.output_groups,
        "resources": version.resources,
        "network": version.network,
    }


def tool_read_text_file(args, user, default_workspace_id=None):
    workspace = _workspace(user, args, default_workspace_id)
    path = args.get("path")
    if not path:
        raise ToolError("path is required.")
    try:
        rel = canonical_to_relative(str(path))
    except InvalidPath as exc:
        raise ToolError(str(exc)) from exc
    max_bytes = min(max(int(args.get("max_bytes", 16384)), 1), 65536)
    try:
        content, truncated, size = storage.read_text(workspace, rel, max_bytes)
    except (UnsupportedPreview, PathNotFound, InvalidPath) as exc:
        raise ToolError(str(exc)) from exc
    return {
        "path": canonical_path(rel),
        "content": content,
        "truncated": truncated,
        "size_bytes": size,
    }


def tool_write_text_file(args, user, default_workspace_id=None):
    workspace = _workspace(user, args, default_workspace_id)
    path = args.get("path")
    if not path:
        raise ToolError("path is required.")
    content = args.get("content")
    if not isinstance(content, str):
        raise ToolError("content must be a string.")
    try:
        file_obj = write_text_file(workspace, str(path), content)
    except (InvalidPath, PathNotFound, FileConflict, UploadTooLarge) as exc:
        raise ToolError(str(exc)) from exc
    return {
        "workspace_id": str(workspace.id),
        "file_id": str(file_obj.id),
        "path": canonical_path(file_obj.path),
        "relative_path": file_obj.path,
        "size_bytes": file_obj.size_bytes,
        "lifecycle": file_obj.lifecycle,
        "message": "Text file written and registered in the workspace.",
    }


def tool_propose_analysis(args, user, default_workspace_id=None):
    workspace = _workspace(user, args, default_workspace_id)
    plan_json = args.get("plan")
    if not isinstance(plan_json, dict):
        raise ToolError("plan must be a JSON object.")
    conversation = None
    conversation_id = args.get("conversation_id")
    if conversation_id:
        try:
            conversation_uuid = uuid.UUID(str(conversation_id))
        except (ValueError, TypeError) as exc:
            raise ToolError("conversation_id must be a UUID.") from exc
        conversation = Conversation.objects.filter(
            pk=conversation_uuid, workspace=workspace
        ).first()
        if conversation is None:
            raise ToolError("Conversation not found or not authorized.")
    try:
        plan = create_plan(
            workspace, user, plan_json, conversation=conversation
        )
    except PlanValidationError as exc:
        return {
            "status": "rejected",
            "plan_id": None,
            "errors": exc.errors,
            "stripped_fields": [],
            "message": (
                "The proposal was rejected by server-side validation. "
                "Correct the errors and propose again. Nothing has run."
            ),
        }
    return {
        "status": "proposed",
        "plan_id": str(plan.id),
        "goal": plan.goal,
        "conversation_id": str(plan.conversation_id) if plan.conversation_id else None,
        "steps": [
            {
                "id": step["id"],
                "display": step["display"],
                "tool_version_id": step["tool_version_id"],
                "outputs": step["outputs"],
            }
            for step in plan.steps
        ],
        "stripped_fields": plan.stripped_fields,
        "errors": [],
        "message": (
            "Plan proposed and awaiting explicit user approval in the UI. "
            "No tool has run."
        ),
    }


def _run_summary(run: AnalysisRun) -> dict:
    return {
        "run_id": str(run.id),
        "plan_id": str(run.plan_id),
        "status": run.status,
        "failure_stage": run.failure_stage,
        "error": run.error,
    }


def tool_start_analysis(args, user, default_workspace_id=None):
    plan = _plan(user, args)
    run = plan.runs.order_by("-created_at").first()
    return {
        "plan_id": str(plan.id),
        "approval": plan.status,
        "run": _run_summary(run) if run else None,
        "message": (
            "This tool only reports approval/run state. It never starts a run; "
            "approval happens through the DNALinux UI."
        ),
    }


def tool_get_run_status(args, user, default_workspace_id=None):
    run = _run(user, args)
    return {
        "run_id": str(run.id),
        "status": run.status,
        "failure_stage": run.failure_stage,
        "error": run.error,
        "steps": [
            {
                "id": str(step.id),
                "step_key": step.step_key,
                "status": step.status,
                "validation": step.validation,
                "error": step.error,
                "failure_stage": step.failure_stage,
                "started_at": step.started_at.isoformat() if step.started_at else None,
                "completed_at": step.completed_at.isoformat()
                if step.completed_at
                else None,
            }
            for step in run.steps.all()
        ],
    }


def tool_get_run_logs(args, user, default_workspace_id=None):
    run = _run(user, args)
    try:
        tail = min(max(int(args.get("tail", 200)), 1), 1000)
    except (TypeError, ValueError) as exc:
        raise ToolError("tail must be an integer.") from exc
    steps = []
    for step in run.steps.all():
        lines = (step.log_tail or "").splitlines()
        selected = lines[-tail:]
        steps.append(
            {
                "step_key": step.step_key,
                "status": step.status,
                "lines": selected,
                "truncated": len(lines) > tail,
            }
        )
    return {"run_id": str(run.id), "tail": tail, "steps": steps}


def tool_get_artifacts(args, user, default_workspace_id=None):
    run = _run(user, args)
    artifacts = run.artifacts.select_related("workspace_file").all()
    return {
        "run_id": str(run.id),
        "artifacts": [
            {
                "file_id": str(artifact.workspace_file_id),
                "path": canonical_path(artifact.path),
                "size_bytes": artifact.size_bytes,
                "output_group": artifact.output_group,
                "format": artifact.format,
                "validation": artifact.validation,
            }
            for artifact in artifacts
        ],
    }


@lru_cache(maxsize=1)
def _skill_catalog() -> list[dict]:
    catalog: list[dict] = []
    root = Path(settings.DNALINUX_SKILLS_DIR)
    for path in sorted(root.glob("*/SKILL.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        match = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
        if not match:
            continue
        name = None
        description = ""
        category = ""
        for line in match.group(1).splitlines():
            stripped = line.strip()
            lower = stripped.lower()
            if lower.startswith("name:"):
                name = stripped.split(":", 1)[1].strip().strip('"').strip("'")
            elif lower.startswith("description:"):
                description = stripped.split(":", 1)[1].strip().strip('"').strip("'")
            elif lower.startswith("category:"):
                category = stripped.split(":", 1)[1].strip().strip('"').strip("'")
        if name:
            catalog.append(
                {
                    "name": name,
                    "description": description,
                    "category": category,
                    "path": path,
                }
            )
    return catalog


def _skill_index() -> dict[str, Path]:
    return {item["name"]: item["path"] for item in _skill_catalog()}


def tool_list_skills(args, user, default_workspace_id=None):
    enabled = list(settings.DNALINUX_ENABLED_SKILLS)
    all_enabled = not enabled or "*" in enabled
    skills = [
        {
            "name": item["name"],
            "description": item["description"],
            "category": item["category"],
        }
        for item in _skill_catalog()
        if all_enabled or item["name"] in enabled
    ]
    return {"count": len(skills), "skills": skills}


def tool_get_skill(args, user, default_workspace_id=None):
    name = str(args.get("name", "")).strip()
    enabled = list(settings.DNALINUX_ENABLED_SKILLS)
    all_enabled = not enabled or "*" in enabled
    if not all_enabled and name not in enabled:
        raise ToolError(
            f"Skill {name!r} is not enabled. Enabled skills: {', '.join(enabled)}."
        )
    path = _skill_index().get(name)
    if path is None:
        raise ToolError(f"Skill {name!r} was not found in the pinned Tonina tree.")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ToolError("The skill could not be read.") from exc
    return {
        "name": name,
        "content": text[:20000],
        "truncated": len(text) > 20000,
        "note": "Skill guidance only. Skill scripts are never executed.",
    }


HANDLERS = {
    "list_files": tool_list_files,
    "list_tools": tool_list_tools,
    "get_tool": tool_get_tool,
    "read_text_file": tool_read_text_file,
    "write_text_file": tool_write_text_file,
    "propose_analysis": tool_propose_analysis,
    "start_analysis": tool_start_analysis,
    "get_run_status": tool_get_run_status,
    "get_run_logs": tool_get_run_logs,
    "get_artifacts": tool_get_artifacts,
    "list_skills": tool_list_skills,
    "get_skill": tool_get_skill,
}


def _workspace_prop():
    return {
        "type": "string",
        "description": "Workspace UUID. Defaults to the configured workspace.",
    }


TOOL_DEFINITIONS = [
    {
        "name": "list_files",
        "description": (
            "List a workspace directory. Returns file_id, path, kind, size, "
            "lifecycle, and source (local or s3). When S3 storage is mounted its "
            "objects appear under s3/. Use file_id values in propose_analysis; "
            "paths are hints."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "workspace_id": _workspace_prop(),
                "path": {"type": "string", "description": "Workspace-relative directory."},
            },
        },
    },
    {
        "name": "list_tools",
        "description": (
            "List enabled runnable tool versions with their input slots and output "
            "groups. This is the authoritative vocabulary source."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"workspace_id": _workspace_prop()},
        },
    },
    {
        "name": "get_tool",
        "description": (
            "Get one tool version's parameter schema, slots, required_when rules, "
            "cardinalities, output groups, and support status."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["tool_version_id"],
            "properties": {
                "tool_version_id": {"type": "string"},
                "workspace_id": _workspace_prop(),
            },
        },
    },
    {
        "name": "read_text_file",
        "description": (
            "Read a bounded plain-text workspace file (including mounted S3 "
            "objects under s3/). Binary and biological previews are not supported."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["path"],
            "properties": {
                "workspace_id": _workspace_prop(),
                "path": {"type": "string"},
                "max_bytes": {"type": "integer", "minimum": 1, "maximum": 65536},
            },
        },
    },
    {
        "name": "write_text_file",
        "description": (
            "Create or replace a small UTF-8 text file in an existing workspace "
            "directory, including mounted S3 folders under s3/ (for example "
            "data/samples.tsv or data/markers.tsv needed by a plan). Returns "
            "file_id, path, and size. Use the returned file_id in propose_analysis; "
            "do not ask the user to upload manifests you can write."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["path", "content"],
            "properties": {
                "workspace_id": _workspace_prop(),
                "path": {
                    "type": "string",
                    "description": (
                        "Workspace-relative path under an existing directory, "
                        "for example data/samples.tsv."
                    ),
                },
                "content": {
                    "type": "string",
                    "description": "Full UTF-8 text content to write.",
                },
            },
        },
    },
    {
        "name": "propose_analysis",
        "description": (
            "Propose a reviewable analysis plan. The server builds and validates it "
            "from tool_version_id/parameters/inputs, strips server-owned fields, and "
            "surfaces it for explicit user approval. It never runs anything."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["plan"],
            "properties": {
                "workspace_id": _workspace_prop(),
                "conversation_id": {
                    "type": "string",
                    "description": "Optional conversation UUID to attach the plan to.",
                },
                "plan": {
                    "type": "object",
                    "description": (
                        "Agent-proposed subset: goal, steps[{id, tool_version_id, "
                        "parameters, inputs}]."
                    ),
                },
            },
        },
    },
    {
        "name": "start_analysis",
        "description": (
            "Report whether a plan is approved and whether a run exists. It never "
            "starts, retries, or bypasses approval."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["plan_id"],
            "properties": {
                "plan_id": {"type": "string"},
                "workspace_id": _workspace_prop(),
            },
        },
    },
    {
        "name": "get_run_status",
        "description": "Get honest run and per-step status, including validation.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["run_id"],
            "properties": {
                "run_id": {"type": "string"},
                "workspace_id": _workspace_prop(),
            },
        },
    },
    {
        "name": "get_run_logs",
        "description": "Get bounded log tails per step for a run.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["run_id"],
            "properties": {
                "run_id": {"type": "string"},
                "tail": {"type": "integer", "minimum": 1, "maximum": 1000},
                "workspace_id": _workspace_prop(),
            },
        },
    },
    {
        "name": "get_artifacts",
        "description": (
            "List validated artifacts for a run with file_id, canonical path, size, "
            "and output group."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["run_id"],
            "properties": {
                "run_id": {"type": "string"},
                "workspace_id": _workspace_prop(),
            },
        },
    },
    {
        "name": "list_skills",
        "description": (
            "List every enabled DNALinux skill with its name, description, and "
            "category. This is the authoritative skill count. list_tools is the "
            "executable tool catalog, not a list of skills."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {},
        },
    },
    {
        "name": "get_skill",
        "description": (
            "Optional fallback to read one enabled Tonina skill's guidance. Native "
            "skill loading is primary; skill scripts are never executed."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name"],
            "properties": {"name": {"type": "string"}},
        },
    },
]


def _result(payload, is_error: bool = False) -> dict:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, indent=2, default=str),
            }
        ],
        "isError": is_error,
    }


def handle_message(message, user, default_workspace_id=None):
    if not isinstance(message, dict):
        return None
    method = message.get("method")
    mid = message.get("id")

    if method == "initialize":
        params = message.get("params") or {}
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {
                    "name": "dnalinux-mcp",
                    "version": settings.DNALINUX_APP_VERSION,
                },
            },
        }
    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {"tools": TOOL_DEFINITIONS},
        }
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = HANDLERS.get(name)
        if handler is None:
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "error": {"code": -32602, "message": f"Unknown tool: {name}"},
            }
        try:
            payload = handler(arguments, user, default_workspace_id)
        except ToolError as exc:
            logger.info("mcp tool=%s error=%s", name, exc)
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": _result(
                    {"error": {"code": "tool_error", "message": str(exc)}},
                    is_error=True,
                ),
            }
        except Exception as exc:  # noqa: BLE001 - never crash the server
            logger.exception("mcp tool=%s crashed", name)
            return {
                "jsonrpc": "2.0",
                "id": mid,
                "result": _result(
                    {
                        "error": {
                            "code": "internal_error",
                            "message": f"{type(exc).__name__}: {str(exc)[:400]}",
                        }
                    },
                    is_error=True,
                ),
            }
        logger.info("mcp tool=%s ok", name)
        return {"jsonrpc": "2.0", "id": mid, "result": _result(payload)}

    if mid is None:
        return None
    return {
        "jsonrpc": "2.0",
        "id": mid,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve(user, default_workspace_id=None):
    """Run the newline-delimited JSON-RPC stdio loop."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_message(message, user, default_workspace_id)
        if response is not None:
            sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            sys.stdout.flush()
