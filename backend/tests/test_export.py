import pytest

from apps.chat.export import build_conversation_export, render_pdf
from apps.chat.models import Message
from apps.files.models import WorkspaceFile
from apps.runs.models import AnalysisPlan, AnalysisRun, RunArtifact, RunStep
from apps.tool_catalog.models import ToolDefinition, ToolVersion

pytestmark = pytest.mark.django_db


def export_url(workspace, conversation):
    return (
        f"/api/v1/workspaces/{workspace.id}/conversations/"
        f"{conversation.id}/export/"
    )


def _seed_result(conversation, workspace, user):
    plan = AnalysisPlan.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal="QC the RNA-seq reads",
        status=AnalysisPlan.Status.APPROVED,
        steps=[
            {
                "id": "qc",
                "index": 0,
                "tool_slug": "fastqc",
                "display": "FastQC 0.13.0",
                "parameters": {"threads": 2},
                "outputs": {"report": ["results/fastqc/report.html"]},
                "input_paths": {"reads": ["data/reads.fastq.gz"]},
            }
        ],
        catalog_revision="2026.12.14-2",
    )
    run = AnalysisRun.objects.create(
        plan=plan,
        workspace=workspace,
        user=user,
        status=AnalysisRun.Status.COMPLETED,
        started_at=plan.created_at,
        completed_at=plan.created_at,
    )
    tool = ToolDefinition.objects.create(slug="fastqc-export-test", name="FastQC")
    version = ToolVersion.objects.create(
        tool=tool,
        adapter="fastqc",
        version="0.13.0",
        display_name="FastQC 0.13.0",
        image_repository="docker.io/biocontainers/fastqc",
        image_tag="0.13.0",
    )
    RunStep.objects.create(
        run=run,
        index=0,
        step_key="qc",
        tool_version=version,
        status=RunStep.Status.COMPLETED,
        exit_code=0,
        command=[
            "fastqc",
            "--outdir",
            "/workspace/results/fastqc",
            "-t",
            "2",
            "/workspace/data/reads.fastq.gz",
        ],
        validation={
            "ok": True,
            "checks": [{"check": "exists", "ok": True}],
        },
    )
    file_obj = WorkspaceFile.objects.create(
        workspace=workspace, path="results/fastqc/report.html", size_bytes=2048
    )
    RunArtifact.objects.create(
        run=run,
        workspace_file=file_obj,
        output_group="report",
        path="results/fastqc/report.html",
        size_bytes=2048,
        format="html",
        validation={"ok": True, "checks": [{"check": "nonempty", "ok": True}]},
    )
    return plan, run


def test_export_data_collects_prompts_answers_and_results(conversation, workspace, user):
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content="Please QC my reads",
        status=Message.Status.COMPLETE,
    )
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content="Here is the plan and result.",
        status=Message.Status.COMPLETE,
        model="hermes-agent",
    )
    plan, run = _seed_result(conversation, workspace, user)

    data = build_conversation_export(conversation)
    assert [m["role"] for m in data["messages"]] == ["user", "assistant"]
    assert data["messages"][0]["content"] == "Please QC my reads"
    assert data["messages"][1]["content"] == "Here is the plan and result."
    assert data["overview"] == {
        "prompts": 1,
        "answers": 1,
        "plans": 1,
        "runs": 1,
        "artifacts": 1,
    }

    result = data["results"][0]
    assert result["id"] == str(plan.id)
    assert result["goal"] == "QC the RNA-seq reads"
    assert result["status_label"] == "Approved"
    assert result["steps"][0]["display"] == "FastQC 0.13.0"
    assert result["runs"][0]["id"] == str(run.id)
    assert result["runs"][0]["summary"].startswith("Completed: 1 of 1 step completed, 1 artifact.")
    assert result["runs"][0]["steps"][0]["exit_code"] == 0
    assert result["runs"][0]["steps"][0]["command"] == [
        "fastqc",
        "--outdir",
        "/workspace/results/fastqc",
        "-t",
        "2",
        "/workspace/data/reads.fastq.gz",
    ]
    assert result["runs"][0]["steps"][0]["validation_summary"] == "1 check passed"
    assert result["runs"][0]["artifacts"][0]["path"] == "results/fastqc/report.html"
    assert result["runs"][0]["reference_numbers"] == [1, 2, 3]
    references = data["references"]
    assert [reference["number"] for reference in references] == [1, 2, 3]
    assert references[0]["name"] == "DNALinux Tonina"
    assert "Tonina: The DNALinux AI Workspace for Bioinformatics (Version " in (
        references[0]["citation"]
    )
    assert references[1]["name"] == "fastqc"
    assert "FastQC: A quality control tool" in references[1]["citation"]
    assert references[-1]["name"] == "OmicsContainers"
    assert "OmicsContainers [Computer software]" in references[-1]["citation"]


def test_export_references_are_numbered_once_across_runs(
    conversation, workspace, user
):
    plan, run = _seed_result(conversation, workspace, user)
    second_run = AnalysisRun.objects.create(
        plan=plan,
        workspace=workspace,
        user=user,
        status=AnalysisRun.Status.COMPLETED,
    )
    step = run.steps.get()
    RunStep.objects.create(
        run=second_run,
        index=0,
        step_key=step.step_key,
        tool_version=step.tool_version,
        status=RunStep.Status.COMPLETED,
        exit_code=0,
        command=step.command,
    )

    data = build_conversation_export(conversation)
    runs = data["results"][0]["runs"]
    assert len(runs) == 2
    assert all(run["reference_numbers"] == [1, 2, 3] for run in runs)
    assert [reference["number"] for reference in data["references"]] == [1, 2, 3]


def test_export_pdf_endpoint_returns_pdf(auth_client, conversation, workspace, user):
    conversation.title = "Genome assembly notes"
    conversation.save(update_fields=["title"])
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content="Please QC my reads",
        status=Message.Status.COMPLETE,
    )
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content="## Result\n\n- **Done** with quality checks",
        status=Message.Status.COMPLETE,
    )
    _seed_result(conversation, workspace, user)

    response = auth_client.get(export_url(workspace, conversation), {"export_format": "pdf"})
    assert response.status_code == 200
    assert response["Content-Type"] == "application/pdf"
    expected = f'filename="test-workspace-{str(conversation.id)[:8]}.pdf"'
    assert expected in response["Content-Disposition"]
    assert response.content.startswith(b"%PDF-")
    assert len(response.content) > 1500


def test_render_pdf_includes_text_when_uncompressed(conversation, workspace, user):
    conversation.title = "Export check"
    conversation.save(update_fields=["title"])
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.USER,
        content="Unique prompt marker",
        status=Message.Status.COMPLETE,
    )
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content="Unique answer marker",
        status=Message.Status.COMPLETE,
    )
    _seed_result(conversation, workspace, user)

    data = build_conversation_export(conversation)
    assert data["title"] == "Test Workspace"
    pdf = render_pdf(data, compress=False)
    assert pdf.startswith(b"%PDF-")
    for expected in (
        b"/Title (Test Workspace)",
        b"Conversation: Export check",
        b"Unique prompt marker",
        b"Unique answer marker",
        b"QC the RNA-seq reads",
        b"results/fastqc/report.html",
        b"Command",
        b"fastqc --outdir /workspace/results/fastqc -t 2 /workspace/data/reads.fastq.gz",
        b"Reference",
        b"[1] DNALinux Tonina",
        b"[2]",
        b"[3]",
        b"10.5281/zenodo.25733735",
        b"Andrews S.",
        b"OmicsContainers",
        b"10.5281/zenodo.25403044",
    ):
        assert expected in pdf
    # Metadata, heading, and footer.
    assert pdf.count(b"Test Workspace") >= 3


def test_export_includes_result_graphics_pages(
    conversation, workspace, user, workspace_root
):
    from PIL import Image

    plan = AnalysisPlan.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal="Run single-cell QC",
        status=AnalysisPlan.Status.APPROVED,
        steps=[{"id": "qc", "index": 0, "tool_slug": "seurat", "display": "Seurat"}],
    )
    run = AnalysisRun.objects.create(
        plan=plan,
        workspace=workspace,
        user=user,
        status=AnalysisRun.Status.COMPLETED,
    )
    image_path = workspace_root / workspace.directory_name / "data" / "elbow.png"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    for x in range(20, 180):
        image.putpixel((x, 50), (0, 0, 0, 255))
    image.save(image_path)
    file_obj = WorkspaceFile.objects.create(
        workspace=workspace, path="data/elbow.png", size_bytes=image_path.stat().st_size
    )
    RunArtifact.objects.create(
        run=run,
        workspace_file=file_obj,
        output_group="elbow_plots",
        path="data/elbow.png",
        size_bytes=file_obj.size_bytes,
        format="png",
        validation={"ok": True, "checks": []},
    )

    data = build_conversation_export(conversation)
    assert len(data["graphics"]) == 1
    assert data["graphics"][0]["path"] == "data/elbow.png"
    assert data["graphics"][0]["image_base64"]

    pdf = render_pdf(data, compress=False)
    assert pdf.startswith(b"%PDF-")
    assert b"Result graphics" in pdf
    assert b"/workspace/data/elbow.png" in pdf
    assert pdf.count(b"/Subtype /Image") == 1


def test_export_includes_authored_figure_graphics(
    conversation, workspace, user, workspace_root
):
    from PIL import Image
    from apps.figures.models import (
        FigureRevision,
        FigureRun,
        FigureWorkflow,
    )

    path = "results/biofigure/demo/rendered/demo-heatmap.png"
    image_path = workspace_root / workspace.directory_name / path
    image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 100), (255, 255, 255)).save(image_path)

    workflow = FigureWorkflow.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal="Expression heatmap",
        status=FigureWorkflow.Status.COMPLETED,
    )
    revision = FigureRevision.objects.create(
        workflow=workflow,
        number=1,
        files=[],
        inputs=[],
        entrypoint="render.R",
        interpreter="Rscript",
        image_repository="dnalinux/biofigure",
        image_tag="3.9.4-src",
        image_digest="sha256:" + "a" * 64,
        limits={},
    )
    FigureRun.objects.create(
        revision=revision,
        workflow=workflow,
        workspace=workspace,
        user=user,
        status=FigureRun.Status.COMPLETED,
        published_paths=[path, "results/biofigure/demo/rendered/other.pdf"],
    )
    failed_workflow = FigureWorkflow.objects.create(
        workspace=workspace,
        user=user,
        conversation=conversation,
        goal="Failed figure",
        status=FigureWorkflow.Status.FAILED,
    )
    failed_revision = FigureRevision.objects.create(
        workflow=failed_workflow,
        number=1,
        files=[],
        inputs=[],
        entrypoint="render.R",
        interpreter="Rscript",
        image_repository="dnalinux/biofigure",
        image_tag="3.9.4-src",
        image_digest="sha256:" + "a" * 64,
        limits={},
    )
    FigureRun.objects.create(
        revision=failed_revision,
        workflow=failed_workflow,
        workspace=workspace,
        user=user,
        status=FigureRun.Status.FAILED,
        published_paths=[path],
    )

    data = build_conversation_export(conversation)
    authored = [item for item in data["graphics"] if item["path"] == path]
    assert len(authored) == 1
    assert authored[0]["goal"] == "Expression heatmap"
    assert authored[0]["output_group"] == "authored_figure"
    assert authored[0]["image_base64"]

    pdf = render_pdf(data, compress=False)
    assert b"Expression heatmap" in pdf
    assert path.encode() in pdf
    assert pdf.count(b"/Subtype /Image") == 1


def test_export_empty_conversation(
    auth_client, conversation, workspace, user
):
    response = auth_client.get(export_url(workspace, conversation), {"export_format": "pdf"})
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert str(conversation.id)[:8] in response["Content-Disposition"]


def test_export_unsupported_format(auth_client, conversation, workspace):
    response = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/conversations/"
        f"{conversation.id}/export/",
        {"export_format": "docx"},
    )
    assert response.status_code == 400
    assert response.data["error"]["code"] == "unsupported_format"


def test_export_isolation_by_owner(conversation, workspace, other_client):
    response = other_client.get(export_url(workspace, conversation), {"export_format": "pdf"})
    assert response.status_code == 404
