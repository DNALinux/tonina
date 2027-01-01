"""Conversation export as Markdown, with the same content as the full PDF.

The answers are already Markdown and go in as they are. Everything else is plain
text, so characters that mean something in Markdown are escaped.

The images can go with the text, as files in a zip.
"""
from __future__ import annotations

import io
import logging
import re
import shlex
import zipfile
from pathlib import PurePosixPath

from django.utils.text import slugify

from .export import (
    _format_bytes,
    _format_dt,
    _format_parameters,
    build_conversation_export,
    export_filename,
)
from .models import Message

logger = logging.getLogger(__name__)

# Who wrote the answers. The name saved with them is the one of the chat service.
_ASSISTANT = "DNALinux-tonina"


_ADDRESS = re.compile(r"(?<![A-Za-z])((?:https?://|www\.)[^\s<]+)")


def _escape(text: str) -> str:
    """One line of plain text."""
    # A backslash next to a web address would become part of it.
    pieces = _ADDRESS.split(text.strip())
    pieces[::2] = [_escape_words(piece) for piece in pieces[::2]]
    pieces[2::2] = [re.sub(r"^\\<", "&lt;", piece) for piece in pieces[2::2]]
    text = "".join(pieces)
    # These only mean something at the start of a line.
    text = re.sub(r"^([#+=>:-])", r"\\\1", text)
    text = re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", text)
    return re.sub(r"(?<=\s)(#+)$", r"\\\1", text)  # or at the end of a heading


def _escape_words(text: str) -> str:
    text = re.sub(r"([\\`*\[<|~])", r"\\\1", text)
    text = re.sub(r"&(?=#?\w+;)", r"\\&", text)
    # Inside a word, as in sample_1, an underscore means nothing.
    return re.sub(r"(?<!\w)_|_(?!\w)", r"\\_", text)


def _line(text) -> str:
    return _escape(" ".join(str(text).split()))


def _code(text: str) -> str:
    """Code inside a line."""
    text = " ".join(str(text).split())
    marks = "`" * (_longest_run(text, "`") + 1)
    space = " " if "`" in text else ""
    return f"{marks}{space}{text}{space}{marks}"


def _code_block(text: str, language: str = "") -> str:
    marks = "`" * max(3, _longest_run(text, "`") + 1)
    return f"{marks}{language}\n{text}\n{marks}"


def _longest_run(text: str, character: str) -> int:
    return max((len(run) for run in re.findall(f"{re.escape(character)}+", text)), default=0)


def _quote(text: str) -> str:
    """What the user wrote, with its line breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if re.search(r"^[ \t]{2,}\S", text, re.MULTILINE):
        return _code_block(text, "text")  # only code keeps the indentation
    lines = [_escape(line) for line in text.split("\n")]
    # Two spaces at the end of a line are a line break.
    return "\n".join(
        f"> {line}  " if line and following else f"> {line}".rstrip()
        for line, following in zip(lines, [*lines[1:], ""])
    )


def _answer(text: str) -> str:
    """An answer as it is. A code block that was cut off is closed."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    opened = ""
    for line in text.split("\n"):
        fence = re.match(r"\s*(`{3,}|~{3,})(.*)", line)
        if not fence:
            continue
        marks, rest = fence.groups()
        if not opened:
            if "`" not in rest:
                opened = marks
        elif marks.startswith(opened) and not rest.strip():
            opened = ""
    return f"{text}\n{opened}" if opened else text


def _details(parts: list) -> str:
    return " · ".join(part for part in parts if part)


def _message_blocks(message: dict) -> list[str]:
    when = _format_dt(message["created_at"])
    if message["role"] == Message.Role.USER:
        content = message["content"]
        return [
            f"### Prompt · {when}",
            _quote(content) if content.strip() else "*Empty prompt.*",
        ]
    if message["role"] == Message.Role.SYSTEM:
        return [f"**{_line(message['content'])}** · {when}"]
    meta = ["Answer", _ASSISTANT, when]
    if message["status"] != Message.Status.COMPLETE:
        meta.append(_line(message["status_label"]))
    blocks = [f"### {_details(meta)}"]
    if message["content"].strip():
        blocks.append(_answer(message["content"]))
    else:
        blocks.append(f"*{_line(message['status_label'])}: no content.*")
    if message.get("error"):
        blocks.append(f"Error: {_line(message['error'])}")
    return blocks


def _step_blocks(step: dict) -> list[str]:
    details = [
        f"**{step['index'] + 1}. {_line(step['tool_display'])}**",
        _line(step["status_label"]),
        f"exit {step['exit_code']}" if step["exit_code"] is not None else "",
        _line(step["validation_summary"]),
        f"error: {_line(step['error'])}" if step["error"] else "",
    ]
    blocks = [_details(details)]
    if step.get("container"):
        blocks.append(f"Container: {_code(step['container'])}")
    if step.get("command"):
        blocks += ["Command:", _code_block(shlex.join(step["command"]), "bash")]
    return blocks


def _run_blocks(run: dict) -> list[str]:
    blocks = [
        f"##### Run {run['short_id']} · {_line(run['status_label'])}",
        f"Started {_format_dt(run['started_at'])} · "
        f"completed {_format_dt(run['completed_at'])}",
        _line(run["summary"]),
    ]
    for step in run["steps"]:
        blocks += _step_blocks(step)
    if run["artifacts"]:
        files = [
            "- "
            + _details(
                [
                    _code(artifact["path"]),
                    _line(artifact["output_group"] or "output"),
                    _line(artifact["format"] or ""),
                    _format_bytes(artifact["size_bytes"]),
                    _line(artifact["validation_summary"]),
                ]
            )
            for artifact in run["artifacts"]
        ]
        blocks += [f"Artifacts ({len(files)}):", "\n".join(files)]
    else:
        blocks.append("No artifacts were registered for this run.")
    if run.get("reference_numbers"):
        numbers = ", ".join(f"\\[{number}]" for number in run["reference_numbers"])
        blocks.append(f"References: {numbers}")
    return blocks


def _result_blocks(number: int, result: dict) -> list[str]:
    blocks = [
        f"### Result {number}: {_line(result['goal'] or 'Untitled plan')}",
        _details(
            [
                f"Plan status: {_line(result['status_label'])}",
                f"Created: {_format_dt(result['created_at'])}",
                f"Steps: {len(result['steps'])}",
                f"Catalog: {_line(result['catalog_revision'])}"
                if result.get("catalog_revision")
                else "",
            ]
        ),
    ]
    if result.get("rejection_reason"):
        blocks.append(f"Rejection reason: {_line(result['rejection_reason'])}")
    if result["steps"]:
        steps = [
            f"{step['index'] + 1}. **{_line(step['display'])}** ({_code(step['id'])}), "
            f"parameters: {_line(_format_parameters(step.get('parameters') or {}))}"
            for step in result["steps"]
        ]
        blocks += ["#### Planned steps", "\n".join(steps)]
    if not result["runs"]:
        return [*blocks, "No runs have been started for this plan."]
    blocks.append("#### Runs and results")
    for run in result["runs"]:
        blocks += _run_blocks(run)
    return blocks


def _reference_blocks(reference: dict) -> list[str]:
    parts = [part for part in (reference.get("citation") or "").split("\n\n") if part.strip()]
    return [
        f"**\\[{reference['number']}] {_line(reference['name'])}**",
        *(
            "  \n".join(_escape(line) for line in part.strip().split("\n"))
            for part in parts
        ),
    ]


def _graphic_blocks(
    number: int, graphic: dict, images: dict[int, str] | None
) -> list[str]:
    size = graphic.get("size_bytes")
    blocks = [
        f"### Result graphic {number}: {_line(graphic.get('goal') or 'Untitled plan')}",
        _details(
            [
                _code(f"/workspace/{graphic['path'].lstrip('/')}"),
                _line(graphic.get("output_group") or ""),
                _line(graphic.get("format") or ""),
                f"Run {graphic['run_short_id']}" if graphic.get("run_short_id") else "",
                _format_bytes(size) if size is not None else "",
            ]
        ),
    ]
    if graphic.get("container"):
        blocks.append(f"Container: {_code(graphic['container'])}")
    if images is not None:
        blocks.append(
            f"![Result graphic {number}]({images[number]})"
            if number in images
            else "The image could not be read."
        )
    return blocks


def render_markdown(data: dict, images: dict[int, str] | None = None) -> str:
    """Render the export data as a Markdown document.

    `images` has the file of each result graphic, by its number. Without it, the
    document only says where the images are in the workspace.
    """
    overview = data.get("overview") or {}
    blocks = [
        f"# {_line(data['title'])}",
        f"Conversation: {_line(data['conversation'])} · "
        f"Exported: {_format_dt(data['exported_at'])}",
        f"{overview.get('prompts', 0)} prompt(s) · "
        f"{overview.get('answers', 0)} answer(s) · "
        f"{overview.get('plans', 0)} result plan(s) · "
        f"{overview.get('runs', 0)} run(s) · "
        f"{overview.get('artifacts', 0)} artifact(s)",
        "## Conversation",
    ]
    if not data["messages"]:
        blocks.append("This conversation has no messages yet.")
    for message in data["messages"]:
        blocks += _message_blocks(message)

    blocks.append("## Result summaries")
    if not data["results"]:
        blocks.append("No analysis plans or runs are linked to this conversation yet.")
    for number, result in enumerate(data["results"], start=1):
        blocks += _result_blocks(number, result)

    if data.get("references"):
        blocks.append("## References")
        for reference in data["references"]:
            blocks += _reference_blocks(reference)

    if data.get("graphics"):
        blocks.append("## Result graphics")
        if images is None:
            blocks.append(
                "The images are not in this file. They are in the workspace, at these "
                "paths."
            )
        for number, graphic in enumerate(data["graphics"], start=1):
            blocks += _graphic_blocks(number, graphic, images)
    return "\n\n".join(blocks) + "\n"


def export_conversation_markdown(conversation) -> tuple[bytes, str, str]:
    """Return (content, content_type, filename) for a Markdown export."""
    data = build_conversation_export(conversation, images=False)
    return (
        render_markdown(data).encode("utf-8"),
        "text/markdown; charset=utf-8",
        export_filename(conversation, extension="md"),
    )


def _image_name(number: int, path: str) -> str:
    """A name that is safe in a link, and not repeated if two files share theirs."""
    file = PurePosixPath(path)
    stem = slugify(file.stem)[:80].strip("-") or "image"
    return f"{number:02d}-{stem}{file.suffix.lower()}"


def export_conversation_markdown_zip(conversation) -> tuple[bytes, str, str]:
    """Return (content, content_type, filename) for Markdown with its images."""
    from services.paths import resolve_workspace_path

    data = build_conversation_export(conversation, images=False)
    filename = export_filename(conversation, extension="zip")
    folder = filename.removesuffix(".zip")
    images = {}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for number, graphic in enumerate(data["graphics"], start=1):
            try:
                _, host = resolve_workspace_path(
                    conversation.workspace,
                    graphic["path"],
                    allow_empty=False,
                    must_exist=True,
                )
                content = host.read_bytes()
            except Exception:  # noqa: BLE001 - the document says it is missing
                logger.warning("Could not export an image", exc_info=True)
                continue
            images[number] = f"images/{_image_name(number, graphic['path'])}"
            # Images are compressed already.
            archive.writestr(f"{folder}/{images[number]}", content)
        archive.writestr(
            f"{folder}/{folder}.md",
            render_markdown(data, images).encode("utf-8"),
            compress_type=zipfile.ZIP_DEFLATED,
        )
    return buffer.getvalue(), "application/zip", filename
