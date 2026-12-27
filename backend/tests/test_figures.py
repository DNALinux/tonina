import hashlib
from pathlib import Path

import pytest

from apps.figures import biofigure, drafts, publishing, sandbox, worker
from apps.figures.models import (
    FigureDraftFile,
    FigureInput,
    FigureRevision,
    FigureReview,
    FigureRun,
    FigureWorkflow,
)
from apps.agent import mcp_server

from .helpers import make_file


@pytest.fixture
def figure_settings(settings, tmp_path, workspace_root):
    settings.DNALINUX_FIGURES_ENABLED = True
    settings.DNALINUX_FIGURES_DIGEST = "sha256:" + "a" * 64
    settings.DNALINUX_FIGURES_STATE_DIR = tmp_path / "figures"
    settings.DNALINUX_FIGURES_MAX_DRAFT_FILE_BYTES = 256 * 1024
    settings.DNALINUX_FIGURES_MAX_DRAFT_TOTAL_BYTES = 1024 * 1024
    settings.DNALINUX_FIGURES_MAX_OUTPUT_BYTES = 1024 * 1024
    return tmp_path / "figures"


def _csv(workspace):
    return make_file(
        workspace,
        "data/expression.csv",
        b"Sample,Group,Expression\nS1,A,1\nS2,A,2\nS3,B,3\nS4,B,4\n",
    )


def _mark_validated(workflow):
    inputs = drafts.input_snapshot(workflow)
    workflow.last_validation = {
        "status": "passed",
        "ok": True,
        "steps": [],
        "draft_manifest": {
            item.path: item.sha256 for item in workflow.draft_files.all()
        },
        "input_manifest": {
            str(item["file_id"]): item["sha256"] for item in inputs
        },
    }
    workflow.save(update_fields=["last_validation"])


def _ready_workflow(workspace, user, figure_settings):
    workflow = drafts.create_workflow(workspace, user, "Make a publication boxplot")
    drafts.write_draft_file(
        workflow,
        "request.yaml",
        "figure_task: group-distribution\ndata_shape: boxplot\n",
    )
    drafts.write_draft_file(
        workflow,
        "design-spec.yaml",
        "title: test\n",
    )
    drafts.write_draft_file(
        workflow,
        "render.R",
        "png('/ftmp/results/figure.png')\n",
    )
    data = _csv(workspace)
    drafts.attach_input(workflow, data.id)
    _mark_validated(workflow)
    return workflow, data


def test_sandbox_command_has_no_workspace_mount_and_only_output_is_writable(tmp_path):
    work = tmp_path / "work"
    sealed_draft = tmp_path / "draft"
    sealed_input = tmp_path / "input"
    for path in (work, sealed_draft, sealed_input):
        path.mkdir()
    command = sandbox.build_command(
        binary="podman",
        name="dnalinux-figure-test",
        image="docker.io/dnalinux/biofigure@sha256:" + "a" * 64,
        work=work,
        sealed_draft=sealed_draft,
        sealed_input=sealed_input,
        argv=["Rscript", "/ftmp/draft/render.R"],
        memory_gb=6,
        cpus=2,
        pids_limit=128,
        timeout_seconds=60,
    )
    volumes = [
        command[index + 1]
        for index, value in enumerate(command)
        if value == "--volume"
    ]
    assert len(volumes) == 3
    assert f"{work}:/ftmp:rw" in volumes
    assert f"{sealed_draft}:/ftmp/draft:ro" in volumes
    assert f"{sealed_input}:/ftmp/input:ro" in volumes
    assert not any("workspace" in item for item in volumes)
    assert "--read-only" in command
    assert command[command.index("--network") + 1] == "none"
    assert command[command.index("--user") + 1] == "65534:65534"
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert "no-new-privileges" in command
    assert command[command.index("--pids-limit") + 1] == "128"
    assert "--privileged" not in command


def test_import_artifacts_only_accepts_valid_regular_files(figure_settings, tmp_path):
    paths = sandbox.make_paths(tmp_path / "run")
    (paths.work / "results").mkdir()
    (paths.work / "results" / "figure.png").write_bytes(
        b"\x89PNG\r\n\x1a\n" + b"0" * 32
    )
    (paths.work / "results" / "fake.png").write_bytes(b"not a png")
    (paths.work / "results" / "page.html").write_text("<script>x</script>")
    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    (paths.work / "results" / "link.txt").symlink_to(outside)
    artifacts = sandbox.import_artifacts(paths)
    assert [item["path"] for item in artifacts] == ["results/figure.png"]
    assert artifacts[0]["format"] == "png"
    assert not (paths.imported / "results" / "fake.png").exists()


def test_submit_approve_and_agent_cannot_approve(
    workspace, user, figure_settings
):
    workflow, data = _ready_workflow(workspace, user, figure_settings)
    revision = drafts.submit_for_approval(workflow)
    workflow.refresh_from_db()
    assert workflow.status == FigureWorkflow.Status.AWAITING_APPROVAL
    assert revision.status == FigureRevision.Status.PROPOSED
    assert revision.inputs[0]["sha256"] == hashlib.sha256(
        (Path(workspace_root_path(workspace)) / "data/expression.csv").read_bytes()
    ).hexdigest()
    run = drafts.approve_revision(revision, user)
    assert run.status == FigureRun.Status.QUEUED
    revision.refresh_from_db()
    assert revision.status == FigureRevision.Status.APPROVED
    # The MCP surface only authors and submits; it has no approval/acceptance tool.
    assert not any(
        word in name
        for name in mcp_server.HANDLERS
        for word in ("approve", "accept", "review", "start_figure")
    )


def workspace_root_path(workspace):
    from services.paths import workspace_root

    return workspace_root(workspace)


def test_changed_input_after_submission_requires_new_revision(
    workspace, user, figure_settings
):
    workflow, data = _ready_workflow(workspace, user, figure_settings)
    revision = drafts.submit_for_approval(workflow)
    host = workspace_root_path(workspace) / data.path
    host.write_bytes(b"Sample,Group,Expression\nS1,A,99\n")
    with pytest.raises(drafts.ApprovalError, match="changed after submission"):
        drafts.approve_revision(revision, user)
    revision.refresh_from_db()
    assert revision.status == FigureRevision.Status.PROPOSED


def test_editing_after_submit_supersedes_proposed_revision(
    workspace, user, figure_settings
):
    workflow, _ = _ready_workflow(workspace, user, figure_settings)
    first = drafts.submit_for_approval(workflow)
    drafts.write_draft_file(workflow, "render.R", "new code\n")
    first.refresh_from_db()
    workflow.refresh_from_db()
    assert first.status == FigureRevision.Status.SUPERSEDED
    assert workflow.status == FigureWorkflow.Status.DRAFT
    assert workflow.last_validation == {}


def test_submit_requires_passing_validation(workspace, user, figure_settings):
    workflow, _ = _ready_workflow(workspace, user, figure_settings)
    workflow.last_validation = {"status": "failed", "ok": False}
    workflow.save(update_fields=["last_validation"])
    with pytest.raises(drafts.DraftError, match="validation"):
        drafts.submit_for_approval(workflow)


def _reviewable_run(workspace, user, figure_settings):
    workflow, _ = _ready_workflow(workspace, user, figure_settings)
    revision = drafts.submit_for_approval(workflow)
    run = drafts.approve_revision(revision, user)
    imported = (
        Path(figure_settings).expanduser()
        / "runs"
        / str(run.id)
        / "imported"
        / "results"
    )
    imported.mkdir(parents=True, exist_ok=True)
    content = b"\x89PNG\r\n\x1a\n" + b"1" * 32
    (imported / "figure.png").write_bytes(content)
    run.status = FigureRun.Status.REVIEW_REQUIRED
    run.artifacts = [
        {
            "path": "results/figure.png",
            "size_bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "format": "png",
        }
    ]
    run.save(update_fields=["status", "artifacts"])
    FigureWorkflow.objects.filter(pk=workflow.pk).update(
        status=FigureWorkflow.Status.REVIEW_REQUIRED
    )
    return workflow, run


def test_acceptance_is_required_before_workspace_publication(
    workspace, user, figure_settings
):
    workflow, run = _reviewable_run(workspace, user, figure_settings)
    root = workspace_root_path(workspace)
    assert not (root / "results" / "biofigure").exists()
    review = drafts.record_review(run, user, "accepted", "looks correct")
    assert review.verdict == FigureReview.Verdict.ACCEPTED
    published = root / review.published_paths[0]
    assert published.is_file()
    assert any("results/figure.png" in path for path in review.published_paths)
    assert any(path.endswith("provenance.json") for path in review.published_paths)
    assert any(path.endswith("source/render.R") for path in review.published_paths)
    workflow.refresh_from_db()
    assert workflow.status == FigureWorkflow.Status.ACCEPTED
    with pytest.raises(drafts.ApprovalError, match="already been reviewed"):
        drafts.record_review(run, user, "accepted")


def test_changes_requested_does_not_publish(workspace, user, figure_settings):
    workflow, run = _reviewable_run(workspace, user, figure_settings)
    drafts.record_review(run, user, "changes_requested", "fix labels")
    workflow.refresh_from_db()
    run.revision.refresh_from_db()
    assert workflow.status == FigureWorkflow.Status.CHANGES_REQUESTED
    assert run.revision.status == FigureRevision.Status.CHANGES_REQUESTED
    assert not (workspace_root_path(workspace) / "results" / "biofigure").exists()


def test_only_owner_can_review(workspace, user, other_user, figure_settings):
    _, run = _reviewable_run(workspace, user, figure_settings)
    with pytest.raises(drafts.ApprovalError, match="owner"):
        drafts.record_review(run, other_user, "accepted")


def test_worker_marks_success_for_visual_review_not_accepted(
    workspace, user, figure_settings, monkeypatch
):
    workflow, _ = _ready_workflow(workspace, user, figure_settings)
    revision = drafts.submit_for_approval(workflow)
    run = drafts.approve_revision(revision, user)
    monkeypatch.setattr(
        worker.sandbox,
        "ensure_pinned_image",
        lambda client=None: ("image@sha256:" + "a" * 64, "sha256:" + "a" * 64),
    )
    monkeypatch.setattr(
        worker.biofigure,
        "preflight_files",
        lambda paths, **kwargs: {"status": "passed", "ok": True, "steps": []},
    )
    called = {}

    def fake_run(paths, **kwargs):
        called["argv"] = kwargs["argv"]
        (paths.work / "results" / "figure.png").parent.mkdir(exist_ok=True)
        (paths.work / "results" / "figure.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + b"2" * 32
        )
        return sandbox.SandboxResult(exit_code=0, log="rendered")

    monkeypatch.setattr(worker.sandbox, "run_isolated", fake_run)
    worker.claim_next_run()
    worker.execute_run(run)
    run.refresh_from_db()
    workflow.refresh_from_db()
    assert called["argv"] == ["Rscript", "/ftmp/draft/render.R"]
    assert run.status == FigureRun.Status.REVIEW_REQUIRED
    assert run.artifacts and run.artifacts[0]["format"] == "png"
    assert workflow.status == FigureWorkflow.Status.REVIEW_REQUIRED
    assert not (workspace_root_path(workspace) / "results" / "biofigure").exists()


def test_worker_refuses_failed_trusted_preflight(
    workspace, user, figure_settings, monkeypatch
):
    workflow, _ = _ready_workflow(workspace, user, figure_settings)
    revision = drafts.submit_for_approval(workflow)
    run = drafts.approve_revision(revision, user)
    monkeypatch.setattr(
        worker.sandbox,
        "ensure_pinned_image",
        lambda client=None: ("image@sha256:" + "a" * 64, "sha256:" + "a" * 64),
    )
    monkeypatch.setattr(
        worker.biofigure,
        "preflight_files",
        lambda paths, **kwargs: {"status": "failed", "ok": False, "steps": []},
    )
    monkeypatch.setattr(
        worker.sandbox,
        "run_isolated",
        lambda *a, **k: pytest.fail("entrypoint must not run after failed preflight"),
    )
    worker.claim_next_run()
    worker.execute_run(run)
    run.refresh_from_db()
    assert run.status == FigureRun.Status.FAILED
    assert "Trusted BioFigure" in run.error


def test_api_review_and_artifact_access_are_owner_only(
    workspace, user, other_client, auth_client, figure_settings
):
    _, run = _reviewable_run(workspace, user, figure_settings)
    file_url = f"/api/v1/figures/runs/{run.id}/files/results/figure.png"
    response = auth_client.get(file_url)
    assert response.status_code == 200
    assert b"".join(response.streaming_content).startswith(b"\x89PNG")
    assert other_client.get(file_url).status_code == 404
    assert (
        other_client.post(
            f"/api/v1/figures/runs/{run.id}/review/",
            {"verdict": "accepted"},
            format="json",
        ).status_code
        == 404
    )
    response = auth_client.post(
        f"/api/v1/figures/runs/{run.id}/review/",
        {"verdict": "accepted", "notes": "checked at print size"},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["review"]["verdict"] == "accepted"
    assert response.data["review"]["published_paths"]


def test_api_lists_only_owned_workflows(
    workspace, other_user, auth_client, other_client, figure_settings
):
    _ready_workflow(workspace, auth_client.handler._force_user, figure_settings)
    response = auth_client.get(
        f"/api/v1/figures/workflows/?workspace_id={workspace.id}"
    )
    assert response.status_code == 200
    assert len(response.data) == 1
    from apps.workspaces.services import create_workspace

    other_workspace = create_workspace(other_user, "Bob workspace")
    response = other_client.get(
        f"/api/v1/figures/workflows/?workspace_id={other_workspace.id}"
    )
    assert response.status_code == 200
    assert response.data == []


def test_trusted_validation_does_not_run_entrypoint(
    workspace, user, figure_settings, monkeypatch
):
    workflow = drafts.create_workflow(workspace, user, "Validate me")
    drafts.write_draft_file(workflow, "request.yaml", "figure_task: test\n")
    drafts.write_draft_file(workflow, "design-spec.yaml", "title: test\n")
    drafts.write_draft_file(workflow, "render.R", "stop('must not run')\n")
    drafts.attach_input(workflow, _csv(workspace).id)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        paths = kwargs["paths"]
        if "prepare_figure.py" in argv[1]:
            (paths.work / "results").mkdir(exist_ok=True)
            (paths.work / "results" / "preparation.json").write_text(
                '{"status": "PREFLIGHT_COMPLETE"}'
            )
        return sandbox.SandboxResult(exit_code=0, log="ok")

    monkeypatch.setattr(biofigure, "_run", fake_run)
    result = biofigure.validate_workflow(workflow)
    assert result["status"] == "passed"
    assert all("render.R" not in " ".join(argv) for argv in calls)
    assert len(calls) == 2


def test_validation_keeps_preparation_receipt_stable_for_unchanged_request(
    workspace, user, figure_settings, monkeypatch
):
    workflow = drafts.create_workflow(workspace, user, "Stable preparation")
    drafts.write_draft_file(workflow, "request.yaml", "figure_task: test\n")
    drafts.write_draft_file(
        workflow, "design-spec.yaml", "reference_evidence:\n  preparation_id: none\n"
    )
    drafts.attach_input(workflow, _csv(workspace).id)
    counter = {"n": 0}

    def fake_run(argv, **kwargs):
        paths = kwargs["paths"]
        if "prepare_figure.py" in argv[1]:
            counter["n"] += 1
            receipt = {
                "status": "PREFLIGHT_COMPLETE",
                "planning_id": "p" * 64,
                "invocation_id": f"inv{counter['n']}",
                "preparation_id": f"{counter['n']:064x}",
            }
            out = paths.work / "results" / "preparation.json"
            out.parent.mkdir(exist_ok=True)
            out.write_text(__import__("json").dumps(receipt))
            return sandbox.SandboxResult(exit_code=0, log="prepared")
        receipt_path = argv[argv.index("--preparation-receipt") + 1]
        receipt = __import__("json").loads(
            (paths.work / receipt_path.removeprefix("/ftmp/")).read_text()
        )
        spec = (paths.sealed_draft / "design-spec.yaml").read_text()
        ok = receipt["preparation_id"] in spec
        return sandbox.SandboxResult(
            exit_code=0 if ok else 1, log="OK" if ok else "preparation_id mismatch"
        )

    monkeypatch.setattr(biofigure, "_run", fake_run)
    first = biofigure.validate_workflow(workflow)
    assert first["ok"] is False
    stable_id = first["preparation_id"]
    assert f"{1:064x}" == stable_id
    drafts.write_draft_file(
        workflow,
        "design-spec.yaml",
        f"reference_evidence:\n  preparation_id: {stable_id}\n",
    )
    second = biofigure.validate_workflow(workflow)
    assert second["ok"] is True
    assert second["preparation_id"] == stable_id
    assert counter["n"] == 2


def test_mcp_can_author_and_submit_but_has_no_approval_tool(
    workspace, user, figure_settings
):
    created = mcp_server.tool_create_figure_workflow(
        {"workspace_id": str(workspace.id), "goal": "MCP figure"}, user
    )
    workflow_id = created["workflow_id"]
    for path, content in (
        ("request.yaml", "figure_task: test\n"),
        ("design-spec.yaml", "title: test\n"),
        ("render.R", "plot()\n"),
    ):
        mcp_server.tool_write_figure_draft_file(
            {"workflow_id": workflow_id, "path": path, "content": content}, user
        )
    data = _csv(workspace)
    mcp_server.tool_attach_figure_input(
        {"workflow_id": workflow_id, "file_id": str(data.id)}, user
    )
    workflow = FigureWorkflow.objects.get(pk=workflow_id)
    _mark_validated(workflow)
    submitted = mcp_server.tool_submit_figure_workflow(
        {"workflow_id": workflow_id}, user
    )
    assert submitted["status"] == "proposed"
    assert "cannot approve" in submitted["message"].lower()
    workflow.refresh_from_db()
    assert workflow.status == FigureWorkflow.Status.AWAITING_APPROVAL
    forbidden = {"approve_figure_revision", "accept_figure", "start_figure"}
    assert forbidden.isdisjoint(mcp_server.HANDLERS)


def test_remove_tree_falls_back_to_podman_unshare(tmp_path, monkeypatch):
    root = tmp_path / "container-owned"
    root.mkdir()
    (root / "x").write_text("x")
    calls = []
    real_rmtree = sandbox.shutil.rmtree

    def denied(path):
        raise PermissionError("container subuid owns files")

    def fake_run(argv, **kwargs):
        calls.append(argv)
        real_rmtree(root)

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(sandbox.shutil, "rmtree", denied)
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    assert sandbox.remove_tree(root) is True
    assert calls and calls[0][1:3] == ["unshare", "rm"]
    assert not root.exists()


def test_biofigure_reference_paths_are_allowlisted():
    assert biofigure._validate_reference_path("SKILL.md") == "SKILL.md"
    assert (
        biofigure._validate_reference_path("examples/portable/boxplot/data.csv")
        == "examples/portable/boxplot/data.csv"
    )
    for path in (
        "examples/genomics-gallery-20261011/planarian-dotplot/plot.csv",
        "../secrets.yaml",
        "patterns/private.json",
    ):
        with pytest.raises(biofigure.BioFigureToolError):
            biofigure._validate_reference_path(path)
