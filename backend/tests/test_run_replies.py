"""The assistant's automatic reply when a run ends."""
import asyncio
import io
import zipfile
from datetime import timedelta

import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.utils import timezone

from apps.agent.models import AgentRun
from apps.chat import run_replies, turns
from apps.chat.export import build_conversation_export, render_pdf
from apps.chat.models import Message
from apps.chat.services import send_message_sync, start_turn_sync
from apps.runs.models import AnalysisRun, RunStep
from apps.runs.plan_builder import approve_plan, create_plan
from apps.runs.report import HEADER, run_report
from apps.runtime_service.services import claim_step, process_step, request_cancel
from config.asgi import application

from .fakes import FakeHermesClient
from .helpers import (
    FakePodmanClient,
    files_for_step,
    make_file,
    tool_version,
    workspace_root,
)

pytestmark = pytest.mark.django_db(transaction=True)

SUMMARY = (
    "PASS\tBasic Statistics\tr1.fastq\n"
    "FAIL\tPer base sequence quality\tr1.fastq\n"
    "WARN\tPer sequence GC content\tr1.fastq\n"
)
DATA = (
    "##FastQC\t0.13.0\n>>Basic Statistics\tpass\n#Measure\tValue\n"
    "Total Sequences\t18357\n%GC\t47\n>>END_MODULE\n"
    ">>Per base sequence quality\tfail\n1\t5.45\n>>END_MODULE\n"
)


def _fastqc_zip(name="r1"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{name}_fastqc/Icons/tick.png", b"\x89PNG")
        archive.writestr(f"{name}_fastqc/summary.txt", SUMMARY)
        archive.writestr(f"{name}_fastqc/fastqc_data.txt", DATA)
    return buffer.getvalue()


@pytest.fixture
def hermes(monkeypatch):
    """Records what the assistant receives."""
    sent = []

    class Client(FakeHermesClient):
        async def stream_chat(self, messages, session_id):
            sent.append(messages)
            async for event in super().stream_chat(messages, session_id):
                yield event

    monkeypatch.setattr("apps.chat.services.HermesClient", Client)
    return sent


def _approve(workspace, user, conversation, goal="Check the reads"):
    reads = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    payload = {
        "goal": goal,
        "steps": [
            {
                "id": "qc",
                "tool_version_id": str(tool_version("fastqc", "0.13.0").id),
                "inputs": {"reads": [{"file_id": str(reads.id)}]},
            }
        ],
    }
    return approve_plan(
        create_plan(workspace, user, payload, conversation=conversation), user
    )


def _execute(run, *, exit_code=0, log_lines=("Analysis complete for r1.fastq",)):
    step = run.steps.get()
    files = files_for_step(step)
    files["results/fastqc/r1_fastqc.zip"] = _fastqc_zip()
    client = FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files,
        exit_code=exit_code,
        log_lines=list(log_lines),
    )
    assert claim_step(client).pk == step.pk
    process_step(step.pk, client)
    _settle(run)


def _settle(run):
    """Move the end of the run out of the short wait for its last log lines."""
    AnalysisRun.objects.filter(pk=run.pk).update(
        completed_at=timezone.now() - timedelta(seconds=5)
    )
    run.refresh_from_db()


def _check():
    """One pass of the background check, until its replies are written."""

    async def check():
        await run_replies.start_due_replies()
        await asyncio.gather(*turns._active_tasks.values())

    asyncio.run(check())


def _roles(conversation):
    return [message.role for message in conversation.messages.all()]


# --- when a reply is due ----------------------------------------------------


def test_successful_run_gets_one_reply(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    assert run.reply_status == AnalysisRun.Reply.PENDING
    _check()
    assert hermes == [], "nothing is sent while the run is still queued"

    _execute(run)
    _check()
    _check()

    assert _roles(conversation) == ["system", "assistant"]
    report, reply = conversation.messages.all()
    assert report.metadata == {
        "kind": "run_report",
        "run_id": str(run.id),
        "goal": "Check the reads",
        "status": "completed",
    }
    assert reply.content == "Hello world"
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.DONE

    # Hermes answers the last message, and only if a user sent it.
    (messages,) = hermes
    assert messages[-1] == {"role": "user", "content": report.content}
    assert "This turn: tell the user how a run went" in messages[0]["content"]
    assert "### Skill: fastqc" in messages[0]["content"]


def test_failed_run_reports_the_error_and_the_log(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run, exit_code=2, log_lines=["Failed to process r1.fastq: truncated"])
    _check()
    report = hermes[0][-1]["content"]
    assert "Result: Failed" in report
    assert "Container exited with code 2." in report
    assert "Failed to process r1.fastq: truncated" in report
    assert conversation.messages.last().status == Message.Status.COMPLETE


@pytest.mark.parametrize("status", ["cancelled", "failed"])
def test_cancelled_run_gets_no_reply(workspace, user, conversation, hermes, status):
    """Stopping a container can also end the run as failed."""
    run = _approve(workspace, user, conversation)
    request_cancel(run, FakePodmanClient())
    AnalysisRun.objects.filter(pk=run.pk).update(status=status)
    _settle(run)
    _check()
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.NONE
    assert not conversation.messages.exists()


def test_no_reply_without_a_chat_or_for_older_runs(workspace, user, conversation, hermes):
    without_chat = _approve(workspace, user, None)
    _execute(without_chat)
    older = _approve(workspace, user, conversation)
    # Runs from before this feature have the field's default.
    AnalysisRun.objects.filter(pk=older.pk).update(reply_status="")
    _execute(older)
    _check()
    assert without_chat.reply_status == AnalysisRun.Reply.NONE
    assert hermes == []


def test_switch_turns_replies_off(auth_client, workspace, user, conversation, hermes):
    url = f"/api/v1/workspaces/{workspace.id}/settings/"
    running = _approve(workspace, user, conversation)
    assert auth_client.patch(url, {"reply_after_runs": False}, format="json").data[
        "reply_after_runs"
    ] is False
    _execute(running)
    workspace.refresh_from_db()
    later = _approve(workspace, user, conversation)
    assert later.reply_status == AnalysisRun.Reply.NONE
    _check()
    assert hermes == [], "it also applies to a run that was already going"


def test_workspaces_from_before_the_switch_get_replies(workspace, user, conversation):
    del workspace.settings["reply_after_runs"]
    workspace.save()
    run = _approve(workspace, user, conversation)
    assert run.reply_status == AnalysisRun.Reply.PENDING


def test_deleted_chat_gets_no_reply(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run)
    conversation.delete()
    _check()
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.NONE


def test_reply_waits_while_the_chat_is_busy(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    start_turn_sync(conversation.id, user.id, "A question")
    _execute(run)
    _check()
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.PENDING
    assert run.reply_attempts == 0
    assert _roles(conversation) == ["user", "assistant"]

    AgentRun.objects.update(status=AgentRun.Status.COMPLETED)
    _check()
    assert _roles(conversation) == ["user", "assistant", "system", "assistant"]


def test_two_runs_in_one_chat_are_answered_in_turn(workspace, user, conversation, hermes):
    first = _approve(workspace, user, conversation, "First")
    _execute(first)
    second = _approve(workspace, user, conversation, "Second")
    _execute(second)
    AnalysisRun.objects.filter(pk=first.pk).update(
        completed_at=timezone.now() - timedelta(minutes=1)
    )
    _check()
    _check()
    goals = [m.metadata["goal"] for m in conversation.messages.filter(role="system")]
    assert goals == ["First", "Second"]


# --- restarts ----------------------------------------------------------------


def _interrupt(run, conversation, user):
    """Leave a reply as a web process that stopped midway would."""
    start_turn_sync(conversation.id, user.id, report_run=run)


def test_restart_retries_once_and_then_says_so(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run)
    _interrupt(run, conversation, user)
    run_replies.recover_interrupted()
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.PENDING
    assert not conversation.messages.exists(), "the partial reply is replaced"

    _interrupt(run, conversation, user)
    run_replies.recover_interrupted()
    run.refresh_from_db()
    assert (run.reply_status, run.reply_attempts) == (AnalysisRun.Reply.DONE, 2)
    reply = conversation.messages.get(role="assistant")
    assert reply.status == Message.Status.FAILED
    assert "restarted" in reply.error
    assert not AgentRun.objects.filter(status=AgentRun.Status.RUNNING).exists()
    _check()
    assert hermes == []


def test_restart_then_reply(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run)
    _interrupt(run, conversation, user)
    run_replies.recover_interrupted()
    _check()
    assert _roles(conversation) == ["system", "assistant"]
    assert conversation.messages.last().content == "Hello world"


def test_failed_reply_is_shown_and_not_repeated(
    workspace, user, conversation, monkeypatch
):
    from .fakes import error_factory

    monkeypatch.setattr("apps.chat.services.HermesClient", error_factory())
    run = _approve(workspace, user, conversation)
    _execute(run)
    _check()
    _check()
    run.refresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.DONE
    reply = conversation.messages.get(role="assistant")
    assert reply.status == Message.Status.FAILED
    assert "upstream exploded" in reply.error


# --- the conversation afterwards ----------------------------------------------


def test_follow_up_remembers_the_report(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run)
    _check()
    send_message_sync(conversation.id, user.id, "Which module failed?")
    system, *history = hermes[-1]
    assert [message["role"] for message in history] == ["user", "assistant", "user"]
    assert history[0]["content"].startswith(HEADER)
    assert "This turn: tell the user" not in system["content"]


def test_regenerate_redoes_only_the_automatic_reply(
    workspace, user, conversation, hermes
):
    send_message_sync(conversation.id, user.id, "Please check my reads")
    run = _approve(workspace, user, conversation)
    _execute(run)
    _check()
    before = list(conversation.messages.values_list("id", flat=True))
    send_message_sync(conversation.id, user.id, regenerate=True)
    after = list(conversation.messages.values_list("id", flat=True))
    assert after[:3] == before[:3] and after[3] != before[3]
    assert hermes[-1][-1]["content"].startswith(HEADER)
    assert "This turn: tell the user how a run went" in hermes[-1][0]["content"]


def test_export_shows_a_line_instead_of_the_report(workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    _execute(run)
    _check()
    data = build_conversation_export(conversation)
    assert [m["content"] for m in data["messages"]] == [
        "Run completed: Check the reads",
        "Hello world",
    ]
    assert data["overview"]["prompts"] == 0
    assert render_pdf(data).startswith(b"%PDF")


def test_api_tells_the_page_what_to_show(auth_client, workspace, user, conversation, hermes):
    run = _approve(workspace, user, conversation)
    plan = auth_client.get(f"/api/v1/plans/{run.plan_id}/").data
    assert str(plan["conversation_id"]) == str(conversation.id)
    assert auth_client.get(f"/api/v1/runs/{run.id}/").data["reply_status"] == "pending"
    _execute(run)
    _check()
    listed = auth_client.get(
        f"/api/v1/workspaces/{workspace.id}/conversations/{conversation.id}/messages/"
    ).data
    assert listed[0]["metadata"]["kind"] == "run_report"


# --- the report ---------------------------------------------------------------


def test_report_has_fastqc_results_and_file_purposes(workspace, user, conversation):
    run = _approve(workspace, user, conversation)
    _execute(run)
    report = run_report(run)
    assert report.startswith(HEADER)
    assert "3 modules: 1 passed, 1 with warnings, 1 failed" in report
    assert "- FAIL: Per base sequence quality" in report
    assert "- Total Sequences: 18357" in report
    assert "5.45" not in report, "only the first section of the data file"
    archive, page = (
        next(line for line in report.splitlines() if line.startswith(f"- {path}"))
        for path in (
            "/workspace/results/fastqc/r1_fastqc.zip",
            "/workspace/results/fastqc/r1_fastqc.html",
        )
    )
    assert "you cannot open it" in archive and "as text and images" in archive
    assert "text, you can read it" in page
    assert str(workspace.directory_name) not in report, "no paths of the server"


@pytest.mark.parametrize("deleted", [False, True])
def test_report_survives_an_unreadable_fastqc_archive(
    workspace, user, conversation, deleted
):
    run = _approve(workspace, user, conversation)
    _execute(run)
    make_file(workspace, "results/fastqc/r1_fastqc.zip", b"PK\x03\x04broken")
    if deleted:
        (workspace_root(workspace) / "results/fastqc/r1_fastqc.zip").unlink()
    report = run_report(run)
    assert "Could not read the FastQC results" in report
    assert workspace.directory_name not in report


def test_report_keeps_the_end_of_a_long_log(workspace, user, conversation):
    run = _approve(workspace, user, conversation)
    _execute(run)
    RunStep.objects.filter(run=run).update(log_tail="start " + "x" * 50_000 + " the end")
    report = run_report(run)
    assert "last 12000 of 50014 characters" in report
    assert "x the end" in report and "start x" not in report
    assert len(report) < 16_000


def test_file_list_for_the_assistant_describes_files(workspace, user, conversation):
    from apps.agent.mcp_server import tool_get_artifacts

    run = _approve(workspace, user, conversation)
    _execute(run)
    files = {
        item["output_group"]: item
        for item in tool_get_artifacts({"run_id": str(run.id)}, user)["artifacts"]
    }
    assert files["qc_data"]["readable"] is False
    assert files["qc_reports"]["readable"] is True
    assert "quality plots" in files["qc_reports"]["description"]


# --- in the open chat -----------------------------------------------------------


class _SlowClient:
    async def stream_chat(self, messages, session_id):
        yield {"event": "delta", "text": "partial"}
        await asyncio.sleep(3600)


async def test_reply_streams_into_an_open_chat_and_can_be_stopped(
    workspace, user, conversation, session_cookie, monkeypatch
):
    monkeypatch.setattr("apps.chat.services.HermesClient", _SlowClient)

    def prepare():
        run = _approve(workspace, user, conversation)
        _execute(run)
        return run

    run = await database_sync_to_async(prepare)()
    chat = WebsocketCommunicator(
        application,
        f"/ws/chat/{conversation.id}/",
        headers=[
            (b"host", b"localhost"),
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={session_cookie}".encode()),
        ],
    )
    assert (await chat.connect())[0]
    assert (await chat.receive_json_from(timeout=5))["type"] == "ready"

    await run_replies.start_due_replies()
    started = await chat.receive_json_from(timeout=5)
    assert started["type"] == "message.started"
    assert started["user_message"]["role"] == "system"
    assert started["user_message"]["metadata"]["run_id"] == str(run.id)
    assert (await chat.receive_json_from(timeout=5))["delta"] == "partial"

    await chat.send_json_to({"type": "message.send", "content": "Meanwhile"})
    assert (await chat.receive_json_from(timeout=5))["code"] == "chat_busy"

    await chat.send_json_to({"type": "message.stop"})
    kinds = {(await chat.receive_json_from(timeout=5))["type"] for _ in range(2)}
    assert kinds == {"message.stopping", "message.stopped"}
    await chat.disconnect()
    await run.arefresh_from_db()
    assert run.reply_status == AnalysisRun.Reply.DONE


async def test_the_background_check_recovers_and_replies(
    workspace, user, conversation, hermes, settings
):
    settings.DNALINUX_RUN_REPLY_POLL_SECONDS = 0.01

    def prepare():
        run = _approve(workspace, user, conversation)
        _execute(run)
        _interrupt(run, conversation, user)

    await database_sync_to_async(prepare)()
    watcher = asyncio.create_task(run_replies._watch())
    reply = None
    for _ in range(200):
        reply = await conversation.messages.filter(
            role="assistant", status="complete"
        ).afirst()
        if reply:
            break
        await asyncio.sleep(0.02)
    watcher.cancel()
    assert reply is not None and reply.content == "Hello world"
