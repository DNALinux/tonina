import pytest

from apps.events.models import EventRecord
from apps.runs import adapters
from apps.runs.models import AnalysisRun, RunArtifact, RunStep
from apps.runs.plan_builder import approve_plan, create_plan
from apps.runtime_service.services import (
    adopt_active_containers,
    claim_step,
    process_step,
    reconcile_runs,
    request_cancel,
)

from .helpers import FakePodmanClient, files_for_step, make_file, tool_version
from services.podman import PodmanClient

pytestmark = pytest.mark.django_db


def _fastqc_plan(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    payload = {
        "goal": "QC",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "parameters": {"threads": 1},
                "inputs": {
                    "reads": [{"file_id": str(f1.id)}, {"file_id": str(f2.id)}]
                },
            }
        ],
    }
    return approve_plan(create_plan(workspace, user, payload), user)


def _chain_plan(workspace, user):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    ref = make_file(workspace, "references/ref.fasta", b">ref\nACGTACGT\n")
    payload = {
        "goal": "Align",
        "steps": [
            {
                "id": "idx",
                "tool_version_id": str(tool_version("bwa", "0.7.17-index").id),
                "inputs": {"reference": {"file_id": str(ref.id)}},
            },
            {
                "id": "mem",
                "tool_version_id": str(tool_version("bwa", "0.7.17-mem").id),
                "inputs": {
                    "reads_1": {"file_id": str(f1.id)},
                    "reads_2": {"file_id": str(f2.id)},
                    "reference": {"file_id": str(ref.id)},
                    "bwa_index": [{"from_step": "idx", "output": "bwa_index"}],
                },
            },
            {
                "id": "sort",
                "tool_version_id": str(tool_version("samtools", "1.20-sort").id),
                "inputs": {"alignment": {"from_step": "mem", "output": "alignment_sam"}},
            },
            {
                "id": "bai",
                "tool_version_id": str(tool_version("samtools", "1.20-index").id),
                "inputs": {"bam": {"from_step": "sort", "output": "sorted_bam"}},
            },
        ],
    }
    return approve_plan(create_plan(workspace, user, payload), user)


def _fake_for(step, *, empty=False, exit_code=0):
    return FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files_for_step(step, empty=empty),
        exit_code=exit_code,
    )


def test_executes_and_registers_artifacts(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    assert step is not None
    process_step(step.id, _fake_for(step))

    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED
    assert step.exit_code == 0
    assert step.command[:2] == ["podman", "run"]
    assert step.command[3] == step.container_name
    assert step.command[-7:] == [
        "fastqc",
        "--outdir",
        "/workspace/results/fastqc",
        "-t",
        "1",
        "/workspace/data/r1.fastq",
        "/workspace/data/r2.fastq",
    ]
    assert step.validation["ok"] is True
    assert run.status == AnalysisRun.Status.COMPLETED
    assert run.artifacts.count() == 4
    assert RunArtifact.objects.filter(output_group="qc_reports").count() == 2
    assert run.provenance["steps"][0]["tool"] == "FastQC 0.12.1"
    event_types = set(EventRecord.objects.values_list("type", flat=True))
    assert {"run.started", "run.step.started", "run.step.completed", "run.completed"}.issubset(
        event_types
    )
    assert "artifact.created" in event_types


def test_podman_build_run_command_records_full_invocation(tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir()
    command = PodmanClient(binary="podman").build_run_command(
        name="container-1",
        image="fastqc:0.12.1",
        argv=["fastqc", "-t", "1", "/workspace/data/r1.fastq"],
        host_workspace=workspace_root,
        memory_gb=4,
        cpus=2,
        network=False,
        env={"B": "2", "A": "1"},
    )
    assert command[:4] == ["podman", "run", "--name", "container-1"]
    assert f"{workspace_root}:/workspace:rw" in command
    assert command[-5:] == [
        "docker.io/library/fastqc:0.12.1",
        "fastqc",
        "-t",
        "1",
        "/workspace/data/r1.fastq",
    ]
    env_index = command.index("--env")
    assert command[env_index : env_index + 4] == [
        "--env",
        "A=1",
        "--env",
        "B=2",
    ]


def test_legacy_inner_command_is_wrapped_with_podman(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    inner = [
        "fastqc",
        "--outdir",
        "/workspace/results/fastqc",
        "-t",
        "1",
        "/workspace/data/r1.fastq",
        "/workspace/data/r2.fastq",
    ]
    step.container_name = "legacy-container"
    step.command = inner
    step.save(update_fields=["container_name", "command"])
    command = adapters.step_command(step)
    assert command[:4] == ["podman", "run", "--name", "legacy-container"]
    assert command[-7:] == inner


def test_validation_failure_is_distinct_from_execution(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    process_step(step.id, _fake_for(step, empty=True))

    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.FAILED
    assert step.failure_stage == AnalysisRun.FailureStage.VALIDATION
    assert step.validation["ok"] is False
    assert run.status == AnalysisRun.Status.FAILED
    assert run.failure_stage == AnalysisRun.FailureStage.VALIDATION
    assert run.artifacts.count() == 0


def test_execution_failure(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    process_step(step.id, _fake_for(step, exit_code=1))

    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.FAILED
    assert step.failure_stage == AnalysisRun.FailureStage.EXECUTION
    assert "exited with code 1" in step.error
    assert run.status == AnalysisRun.Status.FAILED
    assert run.failure_stage == AnalysisRun.FailureStage.EXECUTION


def test_chained_gate_blocks_downstream(workspace, user):
    run = _chain_plan(workspace, user)
    mem = run.steps.get(step_key="mem")
    fake = _fake_for(mem)
    process_step(mem.id, fake)

    mem.refresh_from_db()
    run.refresh_from_db()
    assert mem.status == RunStep.Status.FAILED
    assert "has not completed" in mem.error
    assert run.status == AnalysisRun.Status.FAILED
    assert not any(call.get("image", "").endswith(":0.7.17-3-deb") for call in fake.runs)


def test_chained_execution_succeeds(workspace, user):
    run = _chain_plan(workspace, user)
    digests = {
        f"{step.tool_version.image_repository}:{step.tool_version.image_tag}": step.tool_version.image_digest
        for step in run.steps.all()
    }
    fake = FakePodmanClient(digests=digests)

    for expected in ("idx", "mem", "sort", "bai"):
        step = claim_step()
        assert step is not None and step.step_key == expected
        fake.files = files_for_step(step)
        process_step(step.id, fake)
        step.refresh_from_db()
        assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)

    run.refresh_from_db()
    assert run.status == AnalysisRun.Status.COMPLETED
    assert run.artifacts.filter(output_group="bwa_index").count() == 6
    assert run.artifacts.filter(output_group="alignment_sam").count() == 1
    assert run.artifacts.filter(output_group="sorted_bam").count() == 1
    assert run.artifacts.filter(output_group="bam_index").count() == 1


def test_cancel_queued_run(workspace, user):
    run = _fastqc_plan(workspace, user)
    fake = FakePodmanClient()
    request_cancel(run, fake)
    run.refresh_from_db()
    assert run.status == AnalysisRun.Status.CANCELLED
    assert run.steps.filter(status=RunStep.Status.SKIPPED).count() == 1


def test_cancel_before_processing(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    run.cancel_requested = True
    run.save(update_fields=["cancel_requested"])
    process_step(step.id, FakePodmanClient())
    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.CANCELLED
    assert run.status == AnalysisRun.Status.CANCELLED


def test_adopt_exited_container_completes(workspace, user, workspace_root):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    step.status = RunStep.Status.RUNNING
    step.container_name = "adopted-container"
    step.save(update_fields=["status", "container_name"])
    for rel, content in files_for_step(step).items():
        target = workspace_root / workspace.directory_name / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    fake = FakePodmanClient(
        inspect_state={"State": {"Running": False, "ExitCode": 0}},
        digest=step.tool_version.image_digest,
    )
    assert adopt_active_containers(fake) == 1
    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED
    assert run.status == AnalysisRun.Status.COMPLETED
    assert run.artifacts.count() == 4


def test_adopt_running_container_waits(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    step.status = RunStep.Status.RUNNING
    step.container_name = "still-running"
    step.save(update_fields=["status", "container_name"])

    fake = FakePodmanClient(
        inspect_state={"State": {"Running": True, "ExitCode": 0}}
    )
    assert adopt_active_containers(fake) == 0
    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.RUNNING
    assert run.status == AnalysisRun.Status.RUNNING


def test_adopt_gone_container_interrupts(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    step.status = RunStep.Status.RUNNING
    step.container_name = "gone-again"
    step.save(update_fields=["status", "container_name"])

    assert adopt_active_containers(FakePodmanClient(inspect_state=None)) == 1
    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.INTERRUPTED
    assert run.status == AnalysisRun.Status.INTERRUPTED


def test_reconcile_missing_container_interrupts(workspace, user):
    run = _fastqc_plan(workspace, user)
    step = claim_step()
    step.status = RunStep.Status.RUNNING
    step.container_name = "gone-container"
    step.save(update_fields=["status", "container_name"])

    recovered = reconcile_runs(FakePodmanClient(inspect_state=None))
    assert recovered == 1
    step.refresh_from_db()
    run.refresh_from_db()
    assert step.status == RunStep.Status.INTERRUPTED
    assert run.status == AnalysisRun.Status.INTERRUPTED
