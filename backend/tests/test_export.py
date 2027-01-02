import io
import re
import zipfile

import pytest

from reportlab.platypus import Table

from apps.chat.export import (
    _inline,
    _markdown_flowables,
    _styles,
    build_conversation_export,
    render_pdf,
)
from apps.chat.export_markdown import _answer, _code, _line, _quote, render_markdown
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
        image_tag="0.13.0",
        image_digest="sha256:" + "b" * 64,
        started_at=plan.created_at,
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
        model="hermes-agent",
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
        b"DNALinux-tonina",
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
    assert b"hermes-agent" not in pdf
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
    assert authored[0]["container"].startswith("dnalinux/biofigure:3.9.4-src (sha256:")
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


def _export_parts(text, max_width=490):
    """The parts of an answer in the PDF; a table is a list of rows of text."""
    return [
        [[cell.getPlainText() for cell in row] for row in part._cellvalues]
        if isinstance(part, Table)
        else part.getPlainText()
        for part in _markdown_flowables(text, _styles(), max_width)
    ]


def test_export_keeps_tables():
    text = (
        "Chain A\n"
        "| Residue | Atoms | Distance (Å) |\n"
        "|:---|:---:|---:|\n"
        "| **HIS 87** | `NE2–FE` | 2.14 |\n"
        "| a \\| b | only two |\n"
        "| 1 | 2 | 3 | extra |\n"
        "\n"
        "Chain B"
    )
    assert _export_parts(text) == [
        "Chain A",
        [
            ["Residue", "Atoms", "Distance (Å)"],
            ["HIS 87", "NE2–FE", "2.14"],
            ["a | b", "only two", ""],
            ["1", "2", "3"],
        ],
        "Chain B",
    ]
    table = _markdown_flowables(text, _styles(), 490)[1]
    assert [cell.style.alignment for cell in table._cellvalues[1]] == [0, 1, 2]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("a | b\n--- | ---\n1 | 2", [[["a", "b"], ["1", "2"]]]),
        ("- item\n| a |\n|---|\n| 1 |\n- next", ["item", [["a"], ["1"]], "next"]),
        ("a | b\nc | d", ["a | b c | d"]),
        ("a | b\n--- | --- | ---", ["a | b --- | --- | ---"]),
    ],
)
def test_export_finds_where_tables_start_and_end(text, expected):
    assert _export_parts(text) == expected


@pytest.mark.parametrize(
    "header, row",
    [
        (["a", "b"], ["x" * 400, "word " * 80]),
        ([f"column{n}" for n in range(40)], ["0.1234"] * 40),
        (["a", "b"], ["short", "word " * 6000]),  # a row taller than a page
        (["word " * 3000, "b"], ["1", "2"]),  # a header taller than a page
    ],
)
def test_export_fits_difficult_tables_in_the_page(conversation, workspace, header, row):
    lines = [header, ["---"] * len(header), *[row] * 3]
    text = "\n".join("| " + " | ".join(cells) + " |" for cells in lines)
    (table,) = _markdown_flowables(text, _styles(), 490)
    assert sum(table._colWidths) <= 490.1
    Message.objects.create(
        conversation=conversation, role=Message.Role.ASSISTANT, content=text
    )
    assert render_pdf(build_conversation_export(conversation)).startswith(b"%PDF-")


def test_export_splits_tables_between_rows_and_repeats_the_header():
    rows = "\n".join(f"| row{n} | {'word ' * 60} |" for n in range(20))
    (table,) = _markdown_flowables(
        f"| Residue | Notes |\n|---|---|\n{rows}", _styles(), 490
    )
    table.wrap(490, 400)
    parts = table.split(490, 400)
    # The library puts the content of each cell in a tuple when it splits a table.
    first, second = (
        [row[0][0].getPlainText() for row in part._cellvalues] for part in parts
    )
    assert first[0] == second[0] == "Residue"
    assert first[1:] + second[1:] == [f"row{n}" for n in range(20)]


def _add_script(conversation):
    """Give the seeded step a command with a script, as the Biopython tools have."""
    step = RunStep.objects.get(run__plan__conversation=conversation)
    script = "\n".join(f"line{n} = {n} < 7 and 'x'" for n in range(200))
    step.command = ["python", "-c", script, "contacts", "", "/workspace/data/a.pdb"]
    step.save(update_fields=["command"])


def test_short_pdf_leaves_out_only_the_script(conversation, workspace, user):
    _seed_result(conversation, workspace, user)
    _add_script(conversation)
    data = build_conversation_export(conversation)
    full = render_pdf(data, compress=False)
    short = render_pdf(data, compress=False, short=True)

    assert b"line0 = 0 < 7" in full and b"line199" in full
    assert b"Tonina script" not in full
    assert b"line0" not in short and b"line199" not in short
    assert (
        b"python -c '<Tonina script, 200 lines>' contacts '' /workspace/data/a.pdb"
        in short
    )
    assert b"The script is left out here." in short
    for pdf in (full, short):
        assert b"Container: docker.io/biocontainers/fastqc:0.13.0" in pdf
        assert b"b" * 64 in pdf


def test_short_pdf_keeps_commands_without_a_script(conversation, workspace, user):
    _seed_result(conversation, workspace, user)
    pdf = render_pdf(build_conversation_export(conversation), compress=False, short=True)
    assert (
        b"fastqc --outdir /workspace/results/fastqc -t 2 /workspace/data/reads.fastq.gz"
        in pdf
    )
    assert b"left out here" not in pdf


def test_export_names_no_container_for_a_step_that_did_not_run(
    conversation, workspace, user
):
    _seed_result(conversation, workspace, user)
    RunStep.objects.update(started_at=None)
    data = build_conversation_export(conversation)
    assert data["results"][0]["runs"][0]["steps"][0]["container"] == ""
    assert b"Container:" not in render_pdf(data, compress=False)


def test_short_pdf_endpoint(auth_client, conversation, workspace, user):
    _seed_result(conversation, workspace, user)
    _add_script(conversation)
    url = export_url(workspace, conversation)
    full = auth_client.get(url, {"export_format": "pdf"})
    short = auth_client.get(url, {"export_format": "pdf-short"})
    assert short.status_code == 200
    assert short["Content-Type"] == "application/pdf"
    assert f'-{str(conversation.id)[:8]}-short.pdf"' in short["Content-Disposition"]
    assert short.content.startswith(b"%PDF-")
    assert len(short.content) < len(full.content)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("**HIS 87** and __LYS 66__", "<b>HIS 87</b> and <b>LYS 66</b>"),
        ("**HLA-A*02:01**, **HLA-B*07:02**", "<b>HLA-A*02:01</b>, <b>HLA-B*07:02</b>"),
        ("***both***", "<b><i>both</i></b>"),
        ("*a **b** c*", "<i>a <b>b</b> c</i>"),
        ("2 ** 3 and 4 ** 5", "2 ** 3 and 4 ** 5"),
        ("run__1__R1", "run__1__R1"),
    ],
)
def test_export_finds_bold_text(text, expected):
    assert _inline(text) == expected


def test_export_draws_bold_text_and_code_as_written(conversation, workspace):
    Message.objects.create(
        conversation=conversation,
        role=Message.Role.ASSISTANT,
        content="Some **bold** text\n\n```\nif a < b && c > d:\n```",
    )
    (text, code) = _markdown_flowables(
        conversation.messages.get().content, _styles(), 490
    )
    fonts = {part.text.strip(): part.fontName for part in text.frags}
    assert "Bold" in fonts["bold"] and "Bold" not in fonts["text"]
    pdf = render_pdf(build_conversation_export(conversation), compress=False)
    assert b"if a < b && c > d:" in pdf


def test_markdown_export_has_the_same_content_as_the_full_pdf(
    auth_client, conversation, workspace, user
):
    answer = "## Contacts\n\n| Residue | Å |\n|---|---:|\n| **HIS 87** | 2.14 |"
    for role, content in (
        (Message.Role.USER, "Residues near HEM?\nIn sample_1"),
        (Message.Role.ASSISTANT, answer),
    ):
        Message.objects.create(
            conversation=conversation, role=role, content=content, model="hermes-agent"
        )
    _seed_result(conversation, workspace, user)
    _add_script(conversation)

    response = auth_client.get(
        export_url(workspace, conversation), {"export_format": "markdown"}
    )
    assert response.status_code == 200
    assert response["Content-Type"] == "text/markdown; charset=utf-8"
    expected = f'filename="test-workspace-{str(conversation.id)[:8]}.md"'
    assert expected in response["Content-Disposition"]
    text = response.content.decode("utf-8")
    for part in (
        "# Test Workspace\n",
        "> Residues near HEM?  \n> In sample_1\n",
        "### Answer · DNALinux-tonina · 20",
        f"\n\n{answer}\n\n",
        "### Result 1: QC the RNA-seq reads\n",
        "Container: `docker.io/biocontainers/fastqc:0.13.0 (sha256:",
        "\nline199 = 199 < 7 and ",
        "contacts '' /workspace/data/a.pdb\n```\n",
        "- `results/fastqc/report.html` · report",
        "**\\[1] DNALinux Tonina**",
    ):
        assert part in text
    assert "hermes-agent" not in text
    assert "Tonina script" not in text
    assert "Result graphics" not in text


def test_markdown_export_lists_figures_by_path(conversation, workspace, user):
    _seed_result(conversation, workspace, user)
    RunArtifact.objects.update(path="results/plot_1.png", format="png")
    data = build_conversation_export(conversation, images=False)
    assert [item["image_base64"] for item in data["graphics"]] == [None]
    assert "\n`/workspace/results/plot_1.png` · report · png" in render_markdown(data)


def test_markdown_export_of_an_empty_conversation(auth_client, conversation, workspace):
    response = auth_client.get(
        export_url(workspace, conversation), {"export_format": "markdown"}
    )
    assert response.status_code == 200
    assert "This conversation has no messages yet." in response.content.decode("utf-8")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("HLA-A*02:01 in sample_1", r"HLA-A\*02:01 in sample_1"),
        ("_a_ <b> [x](y) `c` ~d~", r"\_a\_ \<b> \[x](y) \`c\` \~d\~"),
        ("# title", r"\# title"),
        ("1. item", r"1\. item"),
        ("2027.01.01-2", "2027.01.01-2"),
        ("R&D &lt;", r"R&D \&lt;"),
        ("see https://x.org/a_b*c_ *d", r"see https://x.org/a_b*c_ \*d"),
        ("two\nlines", "two lines"),
    ],
)
def test_markdown_export_escapes_plain_text(text, expected):
    assert _line(text) == expected


def test_markdown_export_keeps_code_in_one_piece():
    assert _code("a`b") == "`` a`b ``"
    # Indentation survives only as code; the marks are longer than those inside.
    assert _quote("def f():\n    return '```'") == (
        "````text\ndef f():\n    return '```'\n````"
    )
    # An answer that was stopped inside a code block must not swallow the rest.
    assert _answer("text\n```python\nx = 1") == "text\n```python\nx = 1\n```"
    assert _answer("```\nx\n```") == "```\nx\n```"


def test_markdown_zip_has_the_images(
    auth_client, conversation, workspace, user, workspace_root
):
    _seed_result(conversation, workspace, user)
    artifact = RunArtifact.objects.get()
    paths = ["results/a/Elbow plot (1).PNG", "results/b/Elbow plot (1).PNG", "gone.png"]
    for number, path in enumerate(paths):
        if path != "gone.png":
            host = workspace_root / workspace.directory_name / path
            host.parent.mkdir(parents=True, exist_ok=True)
            host.write_bytes(b"image %d" % number)
        RunArtifact.objects.create(
            run=artifact.run,
            workspace_file=WorkspaceFile.objects.create(
                workspace=workspace, path=path, size_bytes=7
            ),
            output_group="plots",
            path=path,
            size_bytes=7,
            format="png",
        )

    response = auth_client.get(
        export_url(workspace, conversation), {"export_format": "markdown-zip"}
    )
    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    folder = f"test-workspace-{str(conversation.id)[:8]}"
    assert f'filename="{folder}.zip"' in response["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    text = files.pop(f"{folder}/{folder}.md").decode("utf-8")
    links = re.findall(r"!\[Result graphic \d\]\((.+?)\)\n", text)
    # The missing file is the first one, because the paths are in order.
    assert links == ["images/02-elbow-plot-1.png", "images/03-elbow-plot-1.png"]
    assert files == {
        f"{folder}/{links[0]}": b"image 0",
        f"{folder}/{links[1]}": b"image 1",
    }
    assert text.count("The image could not be read.") == 1
    assert "The images are not in this file." not in text


def test_markdown_zip_without_figures(auth_client, conversation, workspace):
    response = auth_client.get(
        export_url(workspace, conversation), {"export_format": "markdown-zip"}
    )
    assert response.status_code == 200
    folder = f"test-workspace-{str(conversation.id)[:8]}"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.namelist() == [f"{folder}/{folder}.md"]
