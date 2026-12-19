import pytest

from apps.runs.models import AnalysisPlan, AnalysisRun
from apps.tool_catalog.models import ToolVersion

from .helpers import make_file, tool_version

pytestmark = pytest.mark.django_db


def _not_integrated_version():
    base = tool_version("spades", "4.2.0")
    return ToolVersion.objects.create(
        tool=base.tool,
        version="test-not-integrated",
        display_name="Test Tool (not integrated)",
        image_repository=base.image_repository,
        image_tag=base.image_tag,
        image_digest="",
        adapter="spades",
        parameter_schema=base.parameter_schema,
        slots=base.slots,
        output_groups=base.output_groups,
        resources=base.resources,
        support_status=ToolVersion.SupportStatus.NOT_INTEGRATED,
        catalog_revision="test",
    )


def _payload(workspace):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    return {
        "workspace_id": str(workspace.id),
        "plan": {
            "goal": "QC",
            "steps": [
                {
                    "id": "s1",
                    "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                    "inputs": {
                        "reads": [
                            {"file_id": str(f1.id)},
                            {"file_id": str(f2.id)},
                        ]
                    },
                }
            ],
        },
    }


def test_tools_list_and_detail(auth_client):
    listing = auth_client.get("/api/v1/tools/")
    assert listing.status_code == 200
    fastqc = next(tool for tool in listing.data if tool["slug"] == "fastqc")
    version = fastqc["versions"][0]
    assert version["support_status"] == "available"
    assert version["image_digest"].startswith("sha256:")

    detail = auth_client.get(f"/api/v1/tools/{version['id']}/")
    assert detail.status_code == 200
    assert detail.data["slots"][0]["name"] == "reads"


def test_validate_requires_integrated_tool(auth_client, workspace):
    version = _not_integrated_version()
    response = auth_client.post(
        f"/api/v1/tools/{version.id}/validate/",
        {"workspace_id": str(workspace.id)},
        format="json",
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "not_available"


def test_plan_create_approve_and_runs(auth_client, workspace):
    created = auth_client.post("/api/v1/plans/", _payload(workspace), format="json")
    assert created.status_code == 201, created.data
    plan = created.data
    assert plan["status"] == "proposed"
    assert plan["steps"][0]["display"] == "FastQC 0.12.1"

    approved = auth_client.post(f"/api/v1/plans/{plan['id']}/approve/", {}, format="json")
    assert approved.status_code == 201, approved.data
    run = approved.data
    assert run["status"] == "queued"
    assert len(run["steps"]) == 1
    assert run["steps"][0]["command"][0] == "fastqc"

    runs = auth_client.get(f"/api/v1/runs/?workspace_id={workspace.id}")
    assert runs.status_code == 200
    assert [item["id"] for item in runs.data] == [run["id"]]

    detail = auth_client.get(f"/api/v1/runs/{run['id']}/")
    assert detail.status_code == 200
    logs = auth_client.get(f"/api/v1/runs/{run['id']}/logs/")
    assert logs.status_code == 200
    assert logs.data["logs"][0]["step_key"] == "s1"
    artifacts = auth_client.get(f"/api/v1/runs/{run['id']}/artifacts/")
    assert artifacts.status_code == 200
    assert artifacts.data == []


def test_plan_includes_latest_run_summary(auth_client, workspace):
    created = auth_client.post("/api/v1/plans/", _payload(workspace), format="json")
    plan_id = created.data["id"]
    assert created.data["latest_run"] is None

    approved = auth_client.post(f"/api/v1/plans/{plan_id}/approve/", {}, format="json")
    run_id = approved.data["id"]

    detail = auth_client.get(f"/api/v1/plans/{plan_id}/")
    assert detail.status_code == 200
    latest = detail.data["latest_run"]
    assert latest["id"] == run_id
    assert latest["status"] == "queued"
    assert latest["step_count"] == 1
    assert latest["steps_completed"] == 0
    assert latest["current_step"] == "s1"
    assert latest["current_step_status"] == "queued"


def test_plan_validation_error_shape(auth_client, workspace):
    payload = {
        "workspace_id": str(workspace.id),
        "plan": {"goal": "bad", "steps": [{"id": "s1", "tool_version_id": "nope"}]},
    }
    response = auth_client.post("/api/v1/plans/", payload, format="json")
    assert response.status_code == 400
    assert response.data["error"]["code"] == "plan_invalid"
    assert response.data["error"]["errors"]


def test_approve_detects_changed_file(auth_client, workspace, workspace_root):
    response = auth_client.post("/api/v1/plans/", _payload(workspace), format="json")
    plan = response.data
    step = plan["steps"][0]
    path = step["input_paths"]["reads"][0]
    host = workspace_root / workspace.directory_name / path
    host.write_bytes(host.read_bytes() + b"changed")

    approved = auth_client.post(f"/api/v1/plans/{plan['id']}/approve/", {}, format="json")
    assert approved.status_code == 409
    assert approved.data["error"]["code"] == "plan_invalidated"
    assert AnalysisRun.objects.count() == 0


def test_reject_plan(auth_client, workspace):
    response = auth_client.post("/api/v1/plans/", _payload(workspace), format="json")
    plan_id = response.data["id"]
    rejected = auth_client.post(
        f"/api/v1/plans/{plan_id}/reject/", {"reason": "not now"}, format="json"
    )
    assert rejected.status_code == 200
    assert rejected.data["status"] == "rejected"
    assert rejected.data["rejection_reason"] == "not now"


def test_cancel_queued_run(auth_client, workspace):
    response = auth_client.post("/api/v1/plans/", _payload(workspace), format="json")
    run = auth_client.post(
        f"/api/v1/plans/{response.data['id']}/approve/", {}, format="json"
    ).data
    cancelled = auth_client.post(f"/api/v1/runs/{run['id']}/cancel/", {}, format="json")
    assert cancelled.status_code == 202
    assert cancelled.data["status"] == "cancelled"


def test_plan_and_run_isolation(workspace, other_client):
    response = other_client.get(f"/api/v1/plans/?workspace_id={workspace.id}")
    assert response.status_code == 404
    response = other_client.get(f"/api/v1/runs/?workspace_id={workspace.id}")
    assert response.status_code == 404
