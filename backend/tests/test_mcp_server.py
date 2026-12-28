import io
import json
import sys

import pytest

from apps.agent import mcp_server
from apps.agent.mcp_server import handle_message, serve, tool_get_artifacts
from apps.chat.models import Conversation
from apps.files.models import WorkspaceFile
from apps.runs.models import AnalysisPlan, RunArtifact
from apps.runs.plan_builder import approve_plan, create_plan
from apps.workspaces.services import create_workspace

from .helpers import make_file, tool_version

pytestmark = pytest.mark.django_db


def _call(name, arguments, user):
    response = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        user,
    )
    payload = json.loads(response["result"]["content"][0]["text"])
    return payload, response["result"]["isError"]


def _fastqc_payload(workspace, f1, f2, conversation=None):
    payload = {
        "goal": "QC the reads",
        "steps": [
            {
                "id": "qc",
                "tool_version_id": str(tool_version("fastqc", "0.13.0").id),
                "parameters": {"threads": 1},
                "inputs": {
                    "reads": [{"file_id": str(f1.id)}, {"file_id": str(f2.id)}]
                },
            }
        ],
    }
    return payload


def test_initialize_and_tools_list(user):
    init = handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        },
        user,
    )
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["serverInfo"]["name"] == "dnalinux-mcp"

    listing = handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, user
    )
    names = {tool["name"] for tool in listing["result"]["tools"]}
    assert names == {
        "list_files",
        "list_tools",
        "get_tool",
        "read_text_file",
        "write_text_file",
        "fetch_url_text",
        "download_url",
        "propose_analysis",
        "start_analysis",
        "get_run_status",
        "get_run_logs",
        "get_artifacts",
        "list_skills",
        "get_skill",
        "search_biofigure_catalog",
        "list_biofigure_references",
        "read_biofigure_reference",
        "profile_figure_data",
        "create_figure_workflow",
        "write_figure_draft_file",
        "delete_figure_draft_file",
        "attach_figure_input",
        "detach_figure_input",
        "validate_figure_workflow",
        "submit_figure_workflow",
        "get_figure_workflow",
    }


def test_notifications_and_unknown_methods(user):
    assert (
        handle_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, user
        )
        is None
    )
    unknown = handle_message(
        {"jsonrpc": "2.0", "id": 3, "method": "nope"}, user
    )
    assert unknown["error"]["code"] == -32601


def test_list_files_returns_file_ids(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    payload, is_error = _call(
        "list_files", {"workspace_id": str(workspace.id), "path": "data"}, user
    )
    assert is_error is False
    assert payload["path"] == "/workspace/data"
    entry = payload["entries"][0]
    assert entry["file_id"] == str(f1.id)
    assert entry["path"] == "data/r1.fastq"


def test_list_tools_returns_only_runnable_tools(workspace, user):
    payload, is_error = _call(
        "list_tools", {"workspace_id": str(workspace.id)}, user
    )
    assert is_error is False
    displays = {tool["display"] for tool in payload["tools"]}
    assert "FastQC 0.13.0" in displays
    assert "SPAdes 4.3.0" in displays
    assert "Biopython 1.89" in displays
    assert len(payload["tools"]) == 41
    fastqc = next(tool for tool in payload["tools"] if tool["tool_slug"] == "fastqc")
    assert set(fastqc) == {
        "tool_version_id",
        "display",
        "tool_slug",
        "category",
        "version",
        "support_status",
    }
    assert "slots" not in fastqc

    details, is_error = _call(
        "list_tools",
        {"workspace_id": str(workspace.id), "tool_slug": "fastqc", "details": True},
        user,
    )
    assert is_error is False
    assert len(details["tools"]) == 1
    assert details["tools"][0]["slots"][0]["name"] == "reads"
    assert details["tools"][0]["output_groups"][0]["name"] == "qc_reports"

    seurat, is_error = _call(
        "list_tools",
        {"workspace_id": str(workspace.id), "tool_slug": "seurat"},
        user,
    )
    assert is_error is False
    assert len(seurat["tools"]) == 6
    assert {tool["tool_slug"] for tool in seurat["tools"]} == {"seurat"}
    assert any(
        tool["version"] == "1.2.0-load-qc" for tool in seurat["tools"]
    )


def test_list_tools_hides_old_catalog_revisions(workspace, user):
    from datetime import timedelta

    from django.utils import timezone

    from apps.tool_catalog.models import ToolVersion

    fastqc = tool_version("fastqc", "0.13.0")
    old = ToolVersion.objects.create(
        tool=fastqc.tool,
        version="0.12.1",
        display_name="FastQC 0.12.1",
        image_repository="docker.io/dnalinux/fastqc",
        image_tag="0.12.1",
        image_digest="sha256:" + "b" * 64,
        adapter="fastqc",
        slots=[{"name": "reads"}],
        output_groups=[{"name": "qc_reports"}],
        support_status=ToolVersion.SupportStatus.AVAILABLE,
        catalog_revision="2026.12.23-1",
    )
    ToolVersion.objects.filter(pk=old.pk).update(
        updated_at=timezone.now() - timedelta(days=1)
    )

    payload, is_error = _call(
        "list_tools",
        {"workspace_id": str(workspace.id), "tool_slug": "fastqc"},
        user,
    )
    assert is_error is False
    assert [tool["version"] for tool in payload["tools"]] == ["0.13.0"]

    # An explicit old tool_version_id remains resolvable for historical plans.
    old_payload, is_error = _call(
        "get_tool", {"tool_version_id": str(old.id)}, user
    )
    assert is_error is False
    assert old_payload["display"] == "FastQC 0.12.1"
    assert old_payload["catalog_revision"] == "2026.12.23-1"


def test_workspace_scoped_tools_require_explicit_workspace_id(workspace, user):
    from apps.files.models import WorkspaceFile
    from apps.agent.mcp_server import handle_message, TOOL_DEFINITIONS

    # Simulate the deployed MCP server having a configured default workspace.
    for name, arguments in (
        ("list_files", {"path": "data"}),
        ("write_text_file", {"path": "data/wrong.txt", "content": "x"}),
        ("propose_analysis", {"plan": {"goal": "x", "steps": []}}),
    ):
        response = handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user,
            default_workspace_id=str(workspace.id),
        )
        payload = json.loads(response["result"]["content"][0]["text"])
        assert response["result"]["isError"] is True
        assert "workspace_id is required" in payload["error"]["message"]

    assert not WorkspaceFile.objects.filter(
        workspace=workspace, path="data/wrong.txt"
    ).exists()

    required_names = {
        "list_files",
        "list_tools",
        "read_text_file",
        "write_text_file",
        "download_url",
        "propose_analysis",
        "profile_figure_data",
        "create_figure_workflow",
    }
    schemas = {tool["name"]: tool["inputSchema"] for tool in TOOL_DEFINITIONS}
    for name in required_names:
        assert "workspace_id" in (schemas[name].get("required") or []), name


def test_get_tool_contract(workspace, user):
    fastqc = tool_version("fastqc", "0.13.0")
    payload, is_error = _call(
        "get_tool", {"tool_version_id": str(fastqc.id)}, user
    )
    assert is_error is False
    assert payload["parameters_schema"]["properties"]["threads"]["default"] == 1
    assert payload["output_groups"][0]["name"] == "qc_reports"


def test_read_text_file_bounded_and_safe(workspace, user):
    make_file(workspace, "notes.txt", b"abcdefghij")
    binary = make_file(workspace, "blob.bin", b"\x00\x01")
    payload, is_error = _call(
        "read_text_file",
        {"workspace_id": str(workspace.id), "path": "notes.txt", "max_bytes": 5},
        user,
    )
    assert is_error is False
    assert payload["content"] == "abcde"
    assert payload["truncated"] is True

    payload, is_error = _call(
        "read_text_file",
        {"workspace_id": str(workspace.id), "path": str(binary.path)},
        user,
    )
    assert is_error is True
    assert "not previewable" in payload["error"]["message"].lower()

    payload, is_error = _call(
        "read_text_file",
        {"workspace_id": str(workspace.id), "path": "../../etc/passwd"},
        user,
    )
    assert is_error is True


def test_write_text_file_creates_and_replaces(workspace, user):
    payload, is_error = _call(
        "write_text_file",
        {
            "workspace_id": str(workspace.id),
            "path": "data/samples.tsv",
            "content": "condition\tfeatures\tbarcodes\tmatrix\nControl\tf\tb\tm\n",
        },
        user,
    )
    assert is_error is False
    assert payload["path"] == "/workspace/data/samples.tsv"
    assert payload["relative_path"] == "data/samples.tsv"
    file_obj = WorkspaceFile.objects.get(pk=payload["file_id"])
    assert file_obj.path == "data/samples.tsv"
    assert file_obj.size_bytes == len(
        "condition\tfeatures\tbarcodes\tmatrix\nControl\tf\tb\tm\n"
    )

    payload2, is_error = _call(
        "write_text_file",
        {
            "workspace_id": str(workspace.id),
            "path": "data/samples.tsv",
            "content": "condition\tfeatures\tbarcodes\tmatrix\nTreated\tf\tb\tm\n",
        },
        user,
    )
    assert is_error is False
    assert payload2["file_id"] == payload["file_id"]
    assert payload2["size_bytes"] != payload["size_bytes"] or payload2["size_bytes"] > 0

    read_payload, is_error = _call(
        "read_text_file",
        {"workspace_id": str(workspace.id), "path": "data/samples.tsv"},
        user,
    )
    assert is_error is False
    assert "Treated" in read_payload["content"]


def test_write_text_file_rejects_unsafe_or_invalid(workspace, user):
    for path in ("../escape.txt", "/etc/passwd", "data/missing/sub/file.tsv"):
        payload, is_error = _call(
            "write_text_file",
            {"workspace_id": str(workspace.id), "path": path, "content": "x"},
            user,
        )
        assert is_error is True

    payload, is_error = _call(
        "write_text_file",
        {"workspace_id": str(workspace.id), "path": "data/x.txt", "content": "a\x00b"},
        user,
    )
    assert is_error is True


def test_write_text_file_manifest_enables_seurat_plan(workspace, user):
    files = {}
    for condition in ("Control", "Irradiated"):
        for kind in ("features", "barcodes", "matrix"):
            files[(condition, kind)] = make_file(
                workspace, f"data/geo/{condition}/{kind}.tsv.gz", b"x\n"
            )
    rows = ["condition\tfeatures\tbarcodes\tmatrix"]
    for condition in ("Control", "Irradiated"):
        rows.append(
            f"{condition}\t"
            f"geo/{condition}/features.tsv.gz\t"
            f"geo/{condition}/barcodes.tsv.gz\t"
            f"geo/{condition}/matrix.tsv.gz"
        )
    written, is_error = _call(
        "write_text_file",
        {
            "workspace_id": str(workspace.id),
            "path": "data/samples.tsv",
            "content": "\n".join(rows) + "\n",
        },
        user,
    )
    assert is_error is False
    manifest_id = written["file_id"]
    plan_payload, is_error = _call(
        "propose_analysis",
        {
            "workspace_id": str(workspace.id),
            "plan": {
                "goal": "Seurat load and QC",
                "steps": [
                    {
                        "id": "load",
                        "tool_version_id": str(
                            tool_version("seurat", "1.2.0-load-qc").id
                        ),
                        "inputs": {
                            "manifest": {"file_id": manifest_id},
                            "features": [
                                {"file_id": str(files[(c, "features")].id)}
                                for c in ("Control", "Irradiated")
                            ],
                            "barcodes": [
                                {"file_id": str(files[(c, "barcodes")].id)}
                                for c in ("Control", "Irradiated")
                            ],
                            "matrix": [
                                {"file_id": str(files[(c, "matrix")].id)}
                                for c in ("Control", "Irradiated")
                            ],
                        },
                    }
                ],
            },
        },
        user,
    )
    assert is_error is False
    assert plan_payload["status"] == "proposed", plan_payload


def test_propose_analysis_creates_unapproved_plan(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    conversation = Conversation.objects.create(workspace=workspace, title="Chat")
    payload, is_error = _call(
        "propose_analysis",
        {
            "workspace_id": str(workspace.id),
            "conversation_id": str(conversation.id),
            "plan": _fastqc_payload(workspace, f1, f2),
        },
        user,
    )
    assert is_error is False
    assert payload["status"] == "proposed"
    plan = AnalysisPlan.objects.get(pk=payload["plan_id"])
    assert plan.status == AnalysisPlan.Status.PROPOSED
    assert plan.conversation == conversation
    assert plan.runs.count() == 0


def test_propose_analysis_returns_specific_errors(workspace, user):
    payload, is_error = _call(
        "propose_analysis",
        {
            "workspace_id": str(workspace.id),
            "plan": {
                "goal": "bad",
                "steps": [
                    {
                        "id": "s1",
                        "tool_version_id": str(tool_version("fastqc", "0.13.0").id),
                        "inputs": {},
                    }
                ],
            },
        },
        user,
    )
    assert is_error is False
    assert payload["status"] == "rejected"
    assert any(error["code"] == "missing_slot" for error in payload["errors"])
    assert AnalysisPlan.objects.count() == 0


def test_start_analysis_reports_and_never_starts(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    plan = create_plan(workspace, user, _fastqc_payload(workspace, f1, f2))
    payload, _ = _call("start_analysis", {"plan_id": str(plan.id)}, user)
    assert payload["approval"] == "proposed"
    assert payload["run"] is None
    plan.refresh_from_db()
    assert plan.runs.count() == 0

    run = approve_plan(plan, user)
    payload, _ = _call("start_analysis", {"plan_id": str(plan.id)}, user)
    assert payload["approval"] == "approved"
    assert payload["run"]["run_id"] == str(run.id)


def test_run_tools_and_artifacts(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    plan = create_plan(workspace, user, _fastqc_payload(workspace, f1, f2))
    run = approve_plan(plan, user)
    step = run.steps.get()
    step.status = "completed"
    step.validation = {"ok": True, "checks": [{"check": "x", "ok": True}]}
    step.log_tail = "line1\nline2\nline3"
    step.save(update_fields=["status", "validation", "log_tail"])

    artifact_file = make_file(
        workspace, "results/fastqc/r1_fastqc.html", b"<html>FastQC</html>"
    )
    RunArtifact.objects.create(
        run=run,
        step=step,
        workspace_file=artifact_file,
        output_group="qc_reports",
        path=artifact_file.path,
        size_bytes=10,
        format="html",
    )

    status_payload, _ = _call("get_run_status", {"run_id": str(run.id)}, user)
    assert status_payload["status"] == "queued"
    assert status_payload["steps"][0]["validation"]["ok"] is True

    logs_payload, _ = _call(
        "get_run_logs", {"run_id": str(run.id), "tail": 2}, user
    )
    assert logs_payload["steps"][0]["lines"] == ["line2", "line3"]

    artifacts_payload, _ = _call(
        "get_artifacts", {"run_id": str(run.id)}, user
    )
    assert artifacts_payload["artifacts"][0]["file_id"] == str(artifact_file.id)
    assert artifacts_payload["artifacts"][0]["path"].startswith("/workspace/results/")


def test_mcp_authorization_blocks_other_workspaces(workspace, other_user):
    foreign = create_workspace(other_user, "Other")
    payload, is_error = _call(
        "list_files", {"workspace_id": str(foreign.id)}, other_user
    )
    assert is_error is False
    payload, is_error = _call(
        "list_files", {"workspace_id": str(foreign.id)}, workspace.owner
    )
    assert is_error is True


def test_list_skills_returns_all(user, settings):
    settings.DNALINUX_ENABLED_SKILLS = ["*"]
    payload, is_error = _call("list_skills", {}, user)
    assert is_error is False
    assert payload["count"] == len(payload["skills"])
    assert payload["count"] >= 39
    names = {skill["name"] for skill in payload["skills"]}
    assert {"fastqc", "protein_structure", "seurat-load-qc"} <= names


def test_get_skill_allows_every_skill_by_default(user, settings):
    settings.DNALINUX_ENABLED_SKILLS = ["*"]
    payload, is_error = _call("get_skill", {"name": "fastqc"}, user)
    assert is_error is False
    assert "FastQC" in payload["content"]
    payload, is_error = _call("get_skill", {"name": "protein_structure"}, user)
    assert is_error is False
    assert "protein_structure" in payload["content"] or "Protein" in payload["content"]


def test_get_skill_can_be_restricted(user, settings):
    settings.DNALINUX_ENABLED_SKILLS = ["fastqc"]
    payload, is_error = _call("get_skill", {"name": "fastqc"}, user)
    assert is_error is False
    payload, is_error = _call("get_skill", {"name": "protein_structure"}, user)
    assert is_error is True
    assert "not enabled" in payload["error"]["message"]


def test_stdio_loop(user, monkeypatch):
    lines = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            }
        ),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n".join(lines) + "\n"))
    output = io.StringIO()
    monkeypatch.setattr(sys, "stdout", output)
    serve(user, None)
    responses = [json.loads(line) for line in output.getvalue().splitlines()]
    assert responses[0]["id"] == 1
    assert responses[1]["result"]["tools"]
    assert len(responses) == 2
