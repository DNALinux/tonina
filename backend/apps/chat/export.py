"""Conversation export: structured export data and PDF rendering.

The export data does not depend on the format. The Markdown exporter, in
export_markdown.py, uses the same data.
"""
from __future__ import annotations

import base64
import html
import io
import re
import shlex
import textwrap
from itertools import zip_longest
from pathlib import Path

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image as RLImage,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .models import Message

# --- Font setup -----------------------------------------------------------

_FONT_DIRS = [
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/usr/share/fonts/dejavu"),
    Path("/usr/local/share/fonts"),
]


def _font_file(name: str) -> Path | None:
    for directory in _FONT_DIRS:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def _register_fonts() -> tuple[str, str, str, bool]:
    """Return (sans, sans_bold, mono, unicode_capable)."""
    regular = _font_file("DejaVuSans.ttf")
    bold = _font_file("DejaVuSans-Bold.ttf")
    mono = _font_file("DejaVuSansMono.ttf")
    if regular and bold and mono:
        try:
            pdfmetrics.registerFont(TTFont("DNALinuxSans", str(regular)))
            pdfmetrics.registerFont(TTFont("DNALinuxSans-Bold", str(bold)))
            pdfmetrics.registerFont(TTFont("DNALinuxMono", str(mono)))
            # Without this, text marked as bold is drawn with the normal font.
            pdfmetrics.registerFontFamily(
                "DNALinuxSans",
                normal="DNALinuxSans",
                bold="DNALinuxSans-Bold",
                italic="DNALinuxSans",
                boldItalic="DNALinuxSans-Bold",
            )
            return "DNALinuxSans", "DNALinuxSans-Bold", "DNALinuxMono", True
        except Exception:  # noqa: BLE001 - fall back to built-in fonts
            pass
    return "Helvetica", "Helvetica-Bold", "Courier", False


SANS, SANS_BOLD, MONO, UNICODE_FONTS = _register_fonts()

# Who wrote the answers. The name saved with them is the one of the chat service.
ASSISTANT_NAME = "DNALinux-tonina"

_STATUS_LABELS = {
    Message.Status.STREAMING: "In progress",
    Message.Status.COMPLETE: "Complete",
    Message.Status.FAILED: "Failed",
    Message.Status.CANCELLED: "Stopped",
}


# --- Data collection ------------------------------------------------------


def _iso(value):
    return value.isoformat() if value else None


def _validation_summary(validation: dict | None) -> str:
    checks = (validation or {}).get("checks") or []
    if not checks:
        return "No validation record"
    failed = sum(1 for check in checks if not check.get("ok"))
    if failed == 0:
        return f"{len(checks)} check{'' if len(checks) == 1 else 's'} passed"
    return f"{failed} of {len(checks)} check{'' if len(checks) == 1 else 's'} failed"


def _run_summary(run, steps, artifacts) -> str:
    total = len(steps)
    completed = sum(1 for step in steps if step.status == "completed")
    status_label = run.get_status_display()
    summary = (
        f"{status_label}: {completed} of {total} step{'' if total == 1 else 's'} "
        f"completed, {len(artifacts)} artifact{'' if len(artifacts) == 1 else 's'}."
    )
    if run.error:
        summary += f" Error: {run.error}"
    return summary


_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg"}


def _is_image_artifact(path: str, artifact_format: str | None) -> bool:
    extension = (path.rsplit(".", 1)[-1] if "." in path else "").lower()
    declared = (artifact_format or "").lower()
    return extension in _IMAGE_EXTENSIONS or declared in _IMAGE_EXTENSIONS


def _encode_result_image(workspace, path: str) -> str | None:
    """Load an image artifact and composite it onto white, as base64 PNG.

    R/ggplot output commonly has a transparent background with dark strokes;
    flattening onto white keeps the plot visible in PDF viewers and dark UIs.
    """
    from services.paths import resolve_workspace_path

    try:
        _, host = resolve_workspace_path(
            workspace, path, allow_empty=False, must_exist=True
        )
        if not host.is_file():
            return None
        with PILImage.open(host) as image:
            image.load()
            rgba = image.convert("RGBA")
            flattened = PILImage.new("RGB", rgba.size, (255, 255, 255))
            flattened.paste(rgba, mask=rgba.getchannel("A"))
            output = io.BytesIO()
            flattened.save(output, format="PNG")
        return base64.b64encode(output.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001 - an unreadable artifact is skipped honestly
        return None


def _container(repository: str, tag: str, digest: str) -> str:
    """The container image; the digest is its exact version, tags can move."""
    return f"{repository}:{tag} ({digest})" if digest else f"{repository}:{tag}"


def _run_report_line(message: Message) -> str:
    """One line in place of the report the assistant received about a run."""
    outcome = str(message.metadata.get("status", "")).replace("_", " ")
    return f"Run {outcome or 'ended'}: {message.metadata.get('goal', '')}"


def build_conversation_export(conversation, *, images: bool = True) -> dict:
    """Collect everything an export needs for one conversation."""
    from apps.runs.adapters import step_command
    from apps.runs.models import AnalysisPlan
    from apps.runs.references import references_for_steps

    messages = list(
        conversation.messages.order_by("created_at", "id")
    )
    exported_messages = [
        {
            "id": str(message.id),
            "role": message.role,
            "content": (
                _run_report_line(message)
                if message.role == Message.Role.SYSTEM
                else message.content
            ),
            "status": message.status,
            "status_label": _STATUS_LABELS.get(message.status, message.status),
            "model": message.model,
            "error": message.error,
            "created_at": _iso(message.created_at),
        }
        for message in messages
    ]

    plans = (
        AnalysisPlan.objects.filter(conversation=conversation)
        .prefetch_related("runs__steps", "runs__artifacts")
        .order_by("created_at", "id")
    )
    results = []
    graphics = []
    numbered_references: list[dict] = []
    reference_numbers: dict[tuple[str, str], int] = {}
    run_count = 0
    artifact_count = 0
    workspace = conversation.workspace
    for plan in plans:
        plan_steps = []
        for index, step in enumerate(plan.steps or []):
            plan_steps.append(
                {
                    "index": step.get("index", index),
                    "id": step.get("id", ""),
                    "display": step.get("display") or step.get("id") or "Step",
                    "parameters": step.get("parameters") or {},
                    "outputs": step.get("outputs") or {},
                    "input_paths": step.get("input_paths") or {},
                }
            )
        runs = []
        for run in sorted(plan.runs.all(), key=lambda item: (item.created_at, str(item.id))):
            steps = sorted(run.steps.all(), key=lambda item: (item.index, str(item.id)))
            artifacts = sorted(run.artifacts.all(), key=lambda item: item.path)
            run_steps = [
                {
                    "index": step.index,
                    "step_key": step.step_key,
                    "tool_display": getattr(step.tool_version, "display_name", step.step_key),
                    "status": step.status,
                    "status_label": step.get_status_display(),
                    "exit_code": step.exit_code,
                    "error": step.error,
                    "failure_stage": step.failure_stage,
                    "command": step_command(step),
                    "container": (
                        _container(
                            step.tool_version.image_repository,
                            step.image_tag or step.tool_version.image_tag,
                            step.image_digest,
                        )
                        if step.started_at
                        else ""
                    ),
                    "validation_summary": _validation_summary(step.validation),
                }
                for step in steps
            ]
            run_artifacts = [
                {
                    "id": str(artifact.id),
                    "path": artifact.path,
                    "output_group": artifact.output_group,
                    "size_bytes": artifact.size_bytes,
                    "format": artifact.format,
                    "validation_summary": _validation_summary(artifact.validation),
                }
                for artifact in artifacts
            ]
            for artifact in artifacts:
                if not _is_image_artifact(artifact.path, artifact.format):
                    continue
                graphics.append(
                    {
                        "artifact_id": str(artifact.id),
                        "path": artifact.path,
                        "output_group": artifact.output_group,
                        "format": artifact.format,
                        "size_bytes": artifact.size_bytes,
                        "goal": plan.goal,
                        "run_id": str(run.id),
                        "run_short_id": str(run.id)[:8],
                        "image_base64": (
                            _encode_result_image(workspace, artifact.path)
                            if images
                            else None
                        ),
                    }
                )
            run_reference_numbers: list[int] = []
            for reference in references_for_steps(steps):
                key = (reference["name"], reference["citation"])
                number = reference_numbers.get(key)
                if number is None:
                    number = len(numbered_references) + 1
                    reference_numbers[key] = number
                    numbered_references.append(
                        {"number": number, **reference}
                    )
                if number not in run_reference_numbers:
                    run_reference_numbers.append(number)
            runs.append(
                {
                    "id": str(run.id),
                    "short_id": str(run.id)[:8],
                    "status": run.status,
                    "status_label": run.get_status_display(),
                    "error": run.error,
                    "failure_stage": run.failure_stage,
                    "started_at": _iso(run.started_at),
                    "completed_at": _iso(run.completed_at),
                    "summary": _run_summary(run, steps, artifacts),
                    "steps": run_steps,
                    "artifacts": run_artifacts,
                    "reference_numbers": run_reference_numbers,
                }
            )
            run_count += 1
            artifact_count += len(run_artifacts)
        results.append(
            {
                "id": str(plan.id),
                "goal": plan.goal,
                "status": plan.status,
                "status_label": plan.get_status_display(),
                "rejection_reason": plan.rejection_reason,
                "catalog_revision": plan.catalog_revision,
                "created_at": _iso(plan.created_at),
                "updated_at": _iso(plan.updated_at),
                "approved_at": _iso(plan.approved_at),
                "rejected_at": _iso(plan.rejected_at),
                "steps": plan_steps,
                "runs": runs,
            }
        )

    # --- Authored figures published by the isolated BioFigure worker ---
    from apps.figures.models import FigureRun, FigureWorkflow
    from services.paths import resolve_workspace_path

    figure_workflows = (
        FigureWorkflow.objects.filter(conversation=conversation)
        .prefetch_related("runs__revision")
        .order_by("created_at", "id")
    )
    for workflow in figure_workflows:
        for run in sorted(
            workflow.runs.all(), key=lambda item: (item.created_at, str(item.id))
        ):
            if run.status != FigureRun.Status.COMPLETED:
                continue
            for path in run.published_paths or []:
                if not _is_image_artifact(path, None):
                    continue
                size_bytes = None
                try:
                    _, host = resolve_workspace_path(
                        workspace, path, allow_empty=False, must_exist=True
                    )
                    if host.is_file():
                        size_bytes = host.stat().st_size
                except Exception:  # noqa: BLE001 - skip missing publication files
                    pass
                graphics.append(
                    {
                        "artifact_id": f"figure-{run.id}-{path}",
                        "path": path,
                        "output_group": "authored_figure",
                        "format": path.rsplit(".", 1)[-1].lower() if "." in path else "",
                        "size_bytes": size_bytes,
                        "goal": workflow.goal,
                        "run_id": str(run.id),
                        "run_short_id": str(run.id)[:8],
                        "workflow_id": str(workflow.id),
                        "container": _container(
                            run.revision.image_repository,
                            run.revision.image_tag,
                            run.image_digest or run.revision.image_digest,
                        ),
                        "image_base64": (
                            _encode_result_image(workspace, path) if images else None
                        ),
                    }
                )

    prompt_count = sum(1 for message in messages if message.role == Message.Role.USER)
    answer_count = sum(1 for message in messages if message.role == Message.Role.ASSISTANT)
    return {
        "id": str(conversation.id),
        "title": conversation.workspace.name,
        "conversation": conversation.title or "New conversation",
        "created_at": _iso(conversation.created_at),
        "updated_at": _iso(conversation.updated_at),
        "exported_at": _iso(timezone.now()),
        "messages": exported_messages,
        "results": results,
        "references": numbered_references,
        "graphics": graphics,
        "overview": {
            "prompts": prompt_count,
            "answers": answer_count,
            "plans": len(results),
            "runs": run_count,
            "artifacts": artifact_count,
        },
    }


# --- PDF rendering --------------------------------------------------------

INLINE_CODE_FONT = MONO


def _printable(text: str) -> str:
    """Text for a code box, which shows it as it is."""
    if not UNICODE_FONTS:
        text = text.encode("cp1252", errors="replace").decode("cp1252")
    return text


def _escape(text: str) -> str:
    """Text for a paragraph, which reads tags such as <b>."""
    return html.escape(_printable(text), quote=False)


def _inline(text: str) -> str:
    escaped = _escape(text)
    code_spans: list[str] = []

    def stash_code(match: re.Match) -> str:
        code_spans.append(match.group(1))
        return f"\x00CODE{len(code_spans) - 1}\x00"

    escaped = re.sub(r"`([^`]+)`", stash_code, escaped)
    escaped = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r"\1 (\2)", escaped)
    # Like the chat: "2 ** 3" and "run__1__R1" are not bold.
    escaped = re.sub(r"\*\*(?!\s)(.+?)(?<!\s)\*\*(?!\*)", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\w)__(?!\s)(.+?)(?<!\s)__(?!\w)", r"<b>\1</b>", escaped)
    # Only whole bold parts inside, because tags that cross stop the export.
    escaped = re.sub(
        r"(?<!\*)\*((?:[^*\n<]|<b>[^<]*</b>)+)\*(?!\*)", r"<i>\1</i>", escaped
    )
    for index, code in enumerate(code_spans):
        escaped = escaped.replace(
            f"\x00CODE{index}\x00",
            f'<font name="{INLINE_CODE_FONT}">{code}</font>',
        )
    return escaped


# A longer argument is the script of a tool, not something the user chose.
_MAX_ARGUMENT_LINES = 5


def _without_scripts(command: list[str]) -> list[str]:
    """The command with a short text in place of each script inside it."""
    return [
        f"<Tonina script, {lines} lines>"
        if (lines := len(argument.strip().splitlines())) > _MAX_ARGUMENT_LINES
        else argument
        for argument in command
    ]


def _wrap_code(text: str, width: int = 96) -> str:
    lines: list[str] = []
    for line in text.splitlines() or [""]:
        if len(line) <= width:
            lines.append(line)
        else:
            lines.extend(
                textwrap.wrap(
                    line,
                    width=width,
                    replace_whitespace=False,
                    drop_whitespace=False,
                )
                or [""]
            )
    return "\n".join(lines)


def _styles() -> dict[str, ParagraphStyle]:
    dark = colors.HexColor("#0f172a")
    muted = colors.HexColor("#475569")
    faint = colors.HexColor("#94a3b8")
    body = ParagraphStyle(
        "Body",
        fontName=SANS,
        fontSize=9.5,
        leading=13.5,
        textColor=dark,
        spaceAfter=5,
    )
    return {
        "Body": body,
        "Title": ParagraphStyle(
            "Title",
            parent=body,
            fontName=SANS_BOLD,
            fontSize=20,
            leading=25,
            spaceAfter=4,
        ),
        "Meta": ParagraphStyle(
            "Meta", parent=body, fontSize=8.5, leading=11.5, textColor=muted
        ),
        "Faint": ParagraphStyle(
            "Faint", parent=body, fontSize=8, leading=11, textColor=faint
        ),
        "Heading1": ParagraphStyle(
            "Heading1",
            parent=body,
            fontName=SANS_BOLD,
            fontSize=15,
            leading=19,
            spaceBefore=14,
            spaceAfter=6,
        ),
        "Heading2": ParagraphStyle(
            "Heading2",
            parent=body,
            fontName=SANS_BOLD,
            fontSize=12,
            leading=15,
            spaceBefore=10,
            spaceAfter=4,
        ),
        "Heading3": ParagraphStyle(
            "Heading3",
            parent=body,
            fontName=SANS_BOLD,
            fontSize=10.5,
            leading=13.5,
            spaceBefore=7,
            spaceAfter=3,
        ),
        "Label": ParagraphStyle(
            "Label",
            parent=body,
            fontName=SANS_BOLD,
            fontSize=8,
            leading=10.5,
            textColor=muted,
            spaceBefore=5,
            spaceAfter=3,
        ),
        "Prompt": ParagraphStyle(
            "Prompt",
            parent=body,
        ),
        "Bullet": ParagraphStyle(
            "Bullet",
            parent=body,
            leftIndent=14,
            bulletIndent=3,
            spaceAfter=2.5,
        ),
        "Quote": ParagraphStyle(
            "Quote",
            parent=body,
            leftIndent=12,
            textColor=muted,
            spaceAfter=5,
        ),
        "Code": ParagraphStyle(
            "Code",
            fontName=MONO,
            fontSize=8,
            leading=10.5,
            textColor=colors.HexColor("#1e293b"),
            backColor=colors.HexColor("#f1f5f9"),
            borderColor=colors.HexColor("#e2e8f0"),
            borderWidth=0.5,
            borderPadding=5,
            spaceBefore=3,
            spaceAfter=7,
        ),
        "Error": ParagraphStyle(
            "Error", parent=body, textColor=colors.HexColor("#b91c1c"), fontSize=9
        ),
    }


# A taller row is cut into several, because a row cannot be larger than a page.
_MAX_ROW_HEIGHT = 500


def _table_cells(line: str) -> list[str]:
    row = line.strip().removeprefix("|")
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    # A "|" that is part of the text is written as "\|".
    return [
        cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)
    ]


def _table_alignments(lines: list[str], index: int) -> list[str] | None:
    """The alignment of each column, if a Markdown table starts at this line."""
    if index + 1 >= len(lines) or not all("|" in line for line in lines[index : index + 2]):
        return None
    marks = _table_cells(lines[index + 1])
    if len(marks) != len(_table_cells(lines[index])):
        return None
    if not all(re.fullmatch(r":?-+:?", mark) for mark in marks):
        return None
    return [
        "LEFT" if not mark.endswith(":") else "CENTER" if mark.startswith(":") else "RIGHT"
        for mark in marks
    ]


def _table_flowable(
    rows: list[list[str]],
    alignments: list[str],
    styles: dict[str, ParagraphStyle],
    max_width: float,
):
    """A table as wide as its text needs, up to the width of the page."""
    columns = range(len(alignments))
    share = max_width / len(alignments)
    # Use smaller text only if the words do not fit. A word that takes more than
    # a third of the page, such as a path, is broken instead.
    for size, longest_word in (
        *((size, limit) for size in (8.5, 7.5, 6.5, 5.5) for limit in (max_width, max_width / 3)),
        (5.5, share),
    ):
        padding = size / 2
        cell_styles = [
            [
                ParagraphStyle(
                    "Cell",
                    parent=styles["Body"],
                    fontName=font,
                    fontSize=size,
                    leading=size * 1.35,
                    alignment={"LEFT": 0, "CENTER": 1, "RIGHT": 2}[alignment],
                    spaceAfter=0,
                )
                for alignment in alignments
            ]
            for font in (SANS_BOLD, SANS)
        ]
        cells = [
            [
                Paragraph(_inline(row[column]), cell_styles[number > 0][column])
                for column in columns
            ]
            for number, row in enumerate(rows)
        ]
        # One point more, so that rounding does not break a line that fits.
        needed = [
            max(min(row[column].minWidth() + 1 + 2 * padding, longest_word) for row in cells)
            for column in columns
        ]
        if sum(needed) <= max_width + 0.01:
            break

    wanted = []
    for column in columns:
        widest = 0
        for row in cells:
            row[column].wrap(10_000, 10_000)
            widest = max(widest, *row[column].getActualLineWidths0(), 0)
        wanted.append(max(widest + 1 + 2 * padding, needed[column]))
    missing = sum(wanted) - sum(needed)
    given = min(1, (max_width - sum(needed)) / missing) if missing else 0
    widths = [low + (high - low) * given for low, high in zip(needed, wanted)]
    header_height = max(
        cell.wrap(width - 2 * padding, 10_000)[1] for cell, width in zip(cells[0], widths)
    )
    short_rows = []
    for row in cells:
        parts = []
        for cell, width in zip(row, widths):
            inner = width - 2 * padding
            cell.wrap(inner, 10_000)
            parts.append([cell])
            while len(cut := parts[-1][-1].split(inner, _MAX_ROW_HEIGHT)) == 2:
                parts[-1][-1:] = cut
        short_rows += zip_longest(*parts, fillvalue="")
    table = Table(
        short_rows,
        colWidths=widths,
        # Repeat the header on each page, unless the rows would not fit below it.
        repeatRows=1 if header_height < 150 else 0,
        hAlign="LEFT",
        spaceBefore=3,
        spaceAfter=8,
    )
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("LEFTPADDING", (0, 0), (-1, -1), padding),
                ("RIGHTPADDING", (0, 0), (-1, -1), padding),
                ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def _markdown_flowables(
    text: str, styles: dict[str, ParagraphStyle], max_width: float
) -> list:
    flowables: list = []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    paragraph_lines: list[str] = []
    index = 0

    def flush_paragraph() -> None:
        if paragraph_lines:
            joined = " ".join(line.strip() for line in paragraph_lines)
            flowables.append(Paragraph(_inline(joined), styles["Body"]))
            paragraph_lines.clear()

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            flush_paragraph()
            index += 1
            code_lines: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            index += 1  # closing fence (or end of text)
            flowables.append(
                Preformatted(
                    _wrap_code(_printable("\n".join(code_lines))), styles["Code"]
                )
            )
            continue

        if not stripped:
            flush_paragraph()
            index += 1
            continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            level = min(len(heading.group(1)), 3)
            flowables.append(
                Paragraph(_inline(heading.group(2).strip()), styles[f"Heading{level}"])
            )
            index += 1
            continue

        if re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            flush_paragraph()
            flowables.append(Spacer(1, 4))
            index += 1
            continue

        bullet = re.match(r"^(\s*)([-*+])\s+(.*)$", line)
        if bullet:
            flush_paragraph()
            item_lines = [bullet.group(3)]
            index += 1
            while (
                index < len(lines)
                and lines[index].strip()
                and not re.match(r"^\s*([-*+]|\d+[.)])\s+", lines[index])
                and not lines[index].strip().startswith(("#", "```", ">"))
                and _table_alignments(lines, index) is None
            ):
                item_lines.append(lines[index].strip())
                index += 1
            flowables.append(
                Paragraph(
                    _inline(" ".join(item_lines)),
                    styles["Bullet"],
                    bulletText="•",
                )
            )
            continue

        ordered = re.match(r"^(\s*)(\d+)[.)]\s+(.*)$", line)
        if ordered:
            flush_paragraph()
            number = ordered.group(2)
            item_lines = [ordered.group(3)]
            index += 1
            while (
                index < len(lines)
                and lines[index].strip()
                and not re.match(r"^\s*([-*+]|\d+[.)])\s+", lines[index])
                and not lines[index].strip().startswith(("#", "```", ">"))
                and _table_alignments(lines, index) is None
            ):
                item_lines.append(lines[index].strip())
                index += 1
            flowables.append(
                Paragraph(
                    _inline(" ".join(item_lines)),
                    styles["Bullet"],
                    bulletText=f"{number}.",
                )
            )
            continue

        if stripped.startswith(">"):
            flush_paragraph()
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(re.sub(r"^\s*>\s?", "", lines[index]))
                index += 1
            flowables.append(
                Paragraph(_inline(" ".join(quote_lines)), styles["Quote"])
            )
            continue

        alignments = _table_alignments(lines, index)
        if alignments:
            flush_paragraph()
            rows = [_table_cells(line)]
            index += 2
            while index < len(lines) and not re.match(
                r"\s*($|#{1,4}\s|```|>|[-*+]\s|\d+[.)]\s)", lines[index]
            ):
                # Like the chat: add cells that are missing, leave out extra ones.
                row = _table_cells(lines[index]) + [""] * len(alignments)
                rows.append(row[: len(alignments)])
                index += 1
            flowables.append(_table_flowable(rows, alignments, styles, max_width))
            continue

        paragraph_lines.append(line)
        index += 1

    flush_paragraph()
    return flowables


def _format_dt(value: str | None) -> str:
    if not value:
        return "—"
    parsed = parse_datetime(value)
    if parsed is None:
        return value
    if timezone.is_aware(parsed):
        parsed = timezone.localtime(parsed)
    return parsed.strftime("%Y-%m-%d %H:%M UTC")


def _format_bytes(size: int | None) -> str:
    if size is None:
        return "—"
    if size < 1024:
        return f"{size} B"
    value = float(size)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024:
            digits = 0 if value >= 100 else 1 if value >= 10 else 2
            return f"{value:.{digits}f} {unit}"
    return f"{value:.1f} PB"


def _format_parameters(parameters: dict) -> str:
    if not parameters:
        return "defaults"
    return ", ".join(
        f"{key}={value if isinstance(value, str) else repr(value)}"
        for key, value in parameters.items()
    )


def _result_image_flowable(graphic: dict, max_width: float, max_height: float):
    encoded = graphic.get("image_base64")
    if not encoded:
        return None
    try:
        payload = base64.b64decode(encoded)
        with PILImage.open(io.BytesIO(payload)) as image:
            width, height = image.size
        if width <= 0 or height <= 0:
            return None
        scale = min(max_width / width, max_height / height)
        flowable = RLImage(
            io.BytesIO(payload),
            width=width * scale,
            height=height * scale,
        )
        flowable.hAlign = "CENTER"
        return flowable
    except Exception:  # noqa: BLE001 - render an honest placeholder instead
        return None


def render_pdf(data: dict, *, compress: bool = True, short: bool = False) -> bytes:
    """Render the export data as a PDF document.

    The short version leaves out the scripts that are inside some commands.
    """
    buffer = io.BytesIO()
    styles = _styles()
    page_width, _page_height = A4
    margin = 18 * mm
    content_width = page_width - 2 * margin

    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=22 * mm,
        title=data.get("title") or "Conversation export",
        author="DNALinux",
        pageCompression=1 if compress else 0,
    )

    story: list = []
    story.append(Paragraph(_escape(data["title"]), styles["Title"]))
    story.append(
        Paragraph(
            _escape(
                f"Conversation: {data['conversation']} · Exported: "
                f"{_format_dt(data['exported_at'])}"
            ),
            styles["Meta"],
        )
    )
    overview = data.get("overview") or {}
    story.append(
        Paragraph(
            _escape(
                f"{overview.get('prompts', 0)} prompt(s) · "
                f"{overview.get('answers', 0)} answer(s) · "
                f"{overview.get('plans', 0)} result plan(s) · "
                f"{overview.get('runs', 0)} run(s) · "
                f"{overview.get('artifacts', 0)} artifact(s)"
            ),
            styles["Meta"],
        )
    )

    # --- Conversation transcript ---
    story.append(Paragraph("Conversation", styles["Heading1"]))
    if not data["messages"]:
        story.append(Paragraph("This conversation has no messages yet.", styles["Meta"]))
    for message in data["messages"]:
        if message["role"] == Message.Role.USER:
            story.append(
                Paragraph(
                    _escape(f"Prompt · {_format_dt(message['created_at'])}"),
                    styles["Label"],
                )
            )
            content = message["content"] or "(empty prompt)"
            prompt_box = Table(
                [[
                    Paragraph(
                        _escape(content).replace("\n", "<br/>"),
                        styles["Prompt"],
                    )
                ]],
                colWidths=[content_width],
            )
            prompt_box.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ecfdf5")),
                        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#a7f3d0")),
                        ("LEFTPADDING", (0, 0), (-1, -1), 7),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            story.append(Spacer(1, 3))
            story.append(prompt_box)
            story.append(Spacer(1, 6))
        elif message["role"] == Message.Role.SYSTEM:
            story.append(
                Paragraph(
                    _escape(
                        f"{message['content']} · {_format_dt(message['created_at'])}"
                    ),
                    styles["Label"],
                )
            )
            story.append(Spacer(1, 6))
        else:
            meta = (
                f"Answer · {ASSISTANT_NAME} · {_format_dt(message['created_at'])}"
            )
            if message["status"] != Message.Status.COMPLETE:
                meta += f" · {message['status_label']}"
            story.append(Paragraph(_escape(meta), styles["Label"]))
            if message["content"].strip():
                story.extend(
                    _markdown_flowables(message["content"], styles, content_width)
                )
            else:
                story.append(
                    Paragraph(
                        f"<i>{_escape(message['status_label'])} — no content.</i>",
                        styles["Meta"],
                    )
                )
            if message.get("error"):
                story.append(
                    Paragraph(_escape(f"Error: {message['error']}"), styles["Error"])
                )
            story.append(Spacer(1, 6))

    # --- Result summaries ---
    story.append(Paragraph("Result summaries", styles["Heading1"]))
    if not data["results"]:
        story.append(
            Paragraph(
                "No analysis plans or runs are linked to this conversation yet.",
                styles["Meta"],
            )
        )
    for number, result in enumerate(data["results"], start=1):
        story.append(
            Paragraph(
                _escape(f"Result {number}: {result['goal'] or 'Untitled plan'}"),
                styles["Heading2"],
            )
        )
        story.append(
            Paragraph(
                _escape(
                    f"Plan status: {result['status_label']} · "
                    f"Created: {_format_dt(result['created_at'])} · "
                    f"Steps: {len(result['steps'])}"
                    + (
                        f" · Catalog: {result['catalog_revision']}"
                        if result.get("catalog_revision")
                        else ""
                    )
                ),
                styles["Meta"],
            )
        )
        if result.get("rejection_reason"):
            story.append(
                Paragraph(
                    _escape(f"Rejection reason: {result['rejection_reason']}"),
                    styles["Meta"],
                )
            )

        if result["steps"]:
            story.append(Paragraph("Planned steps", styles["Heading3"]))
            for step in result["steps"]:
                parameters = _format_parameters(step.get("parameters") or {})
                story.append(
                    Paragraph(
                        _inline(
                            f"**{step['display']}** (`{step['id']}`) — "
                            f"parameters: {parameters}"
                        ),
                        styles["Bullet"],
                        bulletText=f"{step['index'] + 1}.",
                    )
                )

        if not result["runs"]:
            story.append(
                Paragraph(
                    "No runs have been started for this plan.",
                    styles["Meta"],
                )
            )
            continue

        story.append(Paragraph("Runs and results", styles["Heading3"]))
        for run in result["runs"]:
            story.append(
                Paragraph(
                    _escape(
                        f"Run {run['short_id']} — {run['status_label']} · "
                        f"started {_format_dt(run['started_at'])} · "
                        f"completed {_format_dt(run['completed_at'])}"
                    ),
                    styles["Label"],
                )
            )
            story.append(Paragraph(_escape(run["summary"]), styles["Body"]))
            if run.get("error"):
                story.append(
                    Paragraph(
                        _escape(
                            f"Error"
                            + (f" ({run['failure_stage']})" if run.get("failure_stage") else "")
                            + f": {run['error']}"
                        ),
                        styles["Error"],
                    )
                )
            for step in run["steps"]:
                details = [
                    f"**{step['index'] + 1}. {step['tool_display']}** — "
                    f"{step['status_label']}",
                ]
                if step["exit_code"] is not None:
                    details.append(f"exit {step['exit_code']}")
                details.append(step["validation_summary"])
                if step["error"]:
                    details.append(f"error: {step['error']}")
                story.append(
                    Paragraph(
                        _inline(" · ".join(details)),
                        styles["Bullet"],
                        bulletText="•",
                    )
                )
                if step.get("container"):
                    story.append(
                        Paragraph(_escape(f"Container: {step['container']}"), styles["Meta"])
                    )
                if step.get("command"):
                    command = step["command"]
                    if short:
                        command = _without_scripts(command)
                    story.append(Paragraph("Command", styles["Label"]))
                    story.append(
                        Preformatted(
                            _wrap_code(_printable(shlex.join(command))),
                            styles["Code"],
                        )
                    )
                    if command != step["command"]:
                        story.append(
                            Paragraph(
                                "The script is left out here. The complete command is "
                                "in the full PDF and on the Runs page.",
                                styles["Meta"],
                            )
                        )
            if run["artifacts"]:
                story.append(
                    Paragraph(
                        _escape(f"Artifacts ({len(run['artifacts'])})"),
                        styles["Label"],
                    )
                )
                for artifact in run["artifacts"]:
                    details = [
                        f"`{artifact['path']}`",
                        artifact["output_group"] or "output",
                    ]
                    if artifact["format"]:
                        details.append(artifact["format"])
                    details.append(_format_bytes(artifact["size_bytes"]))
                    details.append(artifact["validation_summary"])
                    story.append(
                        Paragraph(
                            _inline(" · ".join(details)),
                            styles["Bullet"],
                            bulletText="•",
                        )
                    )
            else:
                story.append(
                    Paragraph("No artifacts were registered for this run.", styles["Meta"])
                )
            reference_numbers = run.get("reference_numbers") or []
            if reference_numbers:
                markers = ", ".join(f"[{number}]" for number in reference_numbers)
                story.append(
                    Paragraph(
                        _escape(f"References: {markers}"),
                        styles["Meta"],
                    )
                )

    # --- References (numbered once, after all result summaries) ---
    references = data.get("references") or []
    if references:
        story.append(Paragraph("References", styles["Heading1"]))
        for reference in references:
            number = reference.get("number")
            name = reference.get("name")
            title = f"[{number}] {name}".strip() if number is not None else (name or "")
            if title:
                story.append(
                    Paragraph(
                        _inline(f"**{title}**"),
                        styles["Body"],
                    )
                )
            citation = reference.get("citation") or ""
            for block in citation.split("\n\n"):
                if not block.strip():
                    continue
                story.append(
                    Paragraph(
                        _escape(block).replace("\n", "<br/>"),
                        styles["Body"],
                    )
                )

    # --- Result graphics (one image per page at the end) ---
    graphics = data.get("graphics") or []
    if graphics:
        story.append(PageBreak())
        story.append(Paragraph("Result graphics", styles["Heading1"]))
        max_image_height = _page_height - 78 * mm
        for index, graphic in enumerate(graphics, start=1):
            if index > 1:
                story.append(PageBreak())
            goal = graphic.get("goal") or "Untitled plan"
            story.append(
                Paragraph(
                    _escape(f"Result graphic {index}: {goal}"),
                    styles["Heading2"],
                )
            )
            path = graphic.get("path") or ""
            meta_bits = [f"/workspace/{path.lstrip('/')}"]
            if graphic.get("output_group"):
                meta_bits.append(str(graphic["output_group"]))
            if graphic.get("format"):
                meta_bits.append(str(graphic["format"]))
            if graphic.get("run_short_id"):
                meta_bits.append(f"Run {graphic['run_short_id']}")
            if graphic.get("size_bytes") is not None:
                meta_bits.append(_format_bytes(graphic["size_bytes"]))
            story.append(
                Paragraph(_escape(" · ".join(meta_bits)), styles["Meta"])
            )
            if graphic.get("container"):
                story.append(
                    Paragraph(
                        _escape(f"Container: {graphic['container']}"), styles["Meta"]
                    )
                )
            flowable = _result_image_flowable(
                graphic, content_width, max_image_height
            )
            if flowable is not None:
                story.append(Spacer(1, 6))
                story.append(flowable)
            else:
                story.append(
                    Paragraph(
                        "Image preview unavailable for this artifact.",
                        styles["Meta"],
                    )
                )

    title = data.get("title") or "Conversation export"

    def draw_footer(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont(SANS, 8)
        canvas.setFillColor(colors.HexColor("#64748b"))
        footer = f"DNALinux · {title}"
        max_width = page_width - 2 * margin - 40
        while footer and canvas.stringWidth(footer, SANS, 8) > max_width:
            footer = footer[:-2] + "…"
        canvas.drawString(margin, 12 * mm, footer)
        canvas.drawRightString(page_width - margin, 12 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=draw_footer, onLaterPages=draw_footer)
    return buffer.getvalue()


def export_filename(
    conversation, *, short: bool = False, extension: str = "pdf"
) -> str:
    """Name the file after the workspace; the ID tells its conversations apart."""
    slug = slugify(conversation.workspace.name)[:80].strip("-") or "conversation"
    return f"{slug}-{str(conversation.id)[:8]}{'-short' if short else ''}.{extension}"


def export_conversation_pdf(
    conversation, *, short: bool = False
) -> tuple[bytes, str, str]:
    """Return (content, content_type, filename) for a PDF export."""
    data = build_conversation_export(conversation)
    return (
        render_pdf(data, short=short),
        "application/pdf",
        export_filename(conversation, short=short),
    )
