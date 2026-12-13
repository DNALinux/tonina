import pytest

from apps.runs.models import AnalysisPlan, AnalysisRun, RunStep
from apps.runs.plan_builder import (
    PlanValidationError,
    approve_plan,
    build_plan,
    create_plan,
)
from apps.tool_catalog.models import ToolVersion
from apps.workspaces.services import create_workspace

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


def _fastqc_fastp_payload(workspace, f1, f2):
    fastqc = tool_version("fastqc", "0.12.1")
    fastp = tool_version("fastp", "1.3.3")
    return {
        "goal": "QC then trim",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(fastqc.id),
                "parameters": {"threads": 1},
                "inputs": {
                    "reads": [
                        {"file_id": str(f1.id), "path": f1.path},
                        {"file_id": str(f2.id), "path": f2.path},
                    ]
                },
            },
            {
                "id": "s2",
                "tool_version_id": str(fastp.id),
                "parameters": {"qualified_quality_phred": 20},
                "inputs": {
                    "reads_1": {"file_id": str(f1.id), "path": f1.path},
                    "reads_2": {"file_id": str(f2.id), "path": f2.path},
                },
            },
        ],
    }


def _files(workspace):
    f1 = make_file(workspace, "data/r1.fastq", b"@r\nACGT\n+\nIIII\n")
    f2 = make_file(workspace, "data/r2.fastq", b"@r\nACGT\n+\nIIII\n")
    return f1, f2


def test_builds_server_fields_and_outputs(workspace, user):
    f1, f2 = _files(workspace)
    built = build_plan(workspace, user, _fastqc_fastp_payload(workspace, f1, f2))
    assert built["goal"] == "QC then trim"
    assert [step["id"] for step in built["steps"]] == ["s1", "s2"]
    fastqc = built["steps"][0]
    assert fastqc["display"] == "FastQC 0.12.1"
    assert fastqc["image"] == "dnalinux/fastqc"
    assert fastqc["image_digest"].startswith("sha256:")
    assert fastqc["outputs"]["qc_reports"] == [
        "results/fastqc/r1_fastqc.html",
        "results/fastqc/r2_fastqc.html",
    ]
    fastp = built["steps"][1]
    assert fastp["outputs"]["read_1_out"] == ["results/fastp/r1.clean.fq.gz"]
    assert fastp["parameters"]["qualified_quality_phred"] == 20


def test_strips_server_owned_fields(workspace, user):
    f1, f2 = _files(workspace)
    payload = _fastqc_fastp_payload(workspace, f1, f2)
    payload["steps"][0].update(
        {
            "image": "evil/image",
            "image_digest": "sha256:evil",
            "outputs": {"qc_reports": ["results/evil.html"]},
            "display": "Fake",
        }
    )
    built = build_plan(workspace, user, payload)
    assert built["steps"][0]["image"] == "dnalinux/fastqc"
    assert built["steps"][0]["image_digest"].startswith("sha256:")
    assert set(built["stripped_fields"]) == {
        "steps[0].image",
        "steps[0].image_digest",
        "steps[0].outputs",
        "steps[0].display",
    }


def _assert_error(payload, workspace, user, code):
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert code in {error["code"] for error in exc.value.errors}


def test_unknown_slot_rejected(workspace, user):
    f1, f2 = _files(workspace)
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "inputs": {"bogus": {"file_id": str(f1.id)}},
            }
        ],
    }
    _assert_error(payload, workspace, user, "unknown_slot")


def test_missing_required_slot_rejected(workspace, user):
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "inputs": {},
            }
        ],
    }
    _assert_error(payload, workspace, user, "missing_slot")


def test_cardinality_rejected(workspace, user):
    f1, f2 = _files(workspace)
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastp", "1.3.3").id),
                "inputs": {
                    "reads_1": [
                        {"file_id": str(f1.id)},
                        {"file_id": str(f2.id)},
                    ],
                    "reads_2": {"file_id": str(f2.id)},
                },
            }
        ],
    }
    _assert_error(payload, workspace, user, "cardinality")


def test_duplicate_step_id_rejected(workspace, user):
    payload = {
        "goal": "x",
        "steps": [
            {"id": "s1", "tool_version_id": str(tool_version("fastqc", "0.12.1").id), "inputs": {}},
            {"id": "s1", "tool_version_id": str(tool_version("fastqc", "0.12.1").id), "inputs": {}},
        ],
    }
    _assert_error(payload, workspace, user, "duplicate_step_id")


def test_forward_reference_rejected(workspace, user):
    f1, f2 = _files(workspace)
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("samtools", "1.20-sort").id),
                "inputs": {"alignment": {"from_step": "s2", "output": "sorted_bam"}},
            },
            {
                "id": "s2",
                "tool_version_id": str(tool_version("samtools", "1.20-sort").id),
                "inputs": {"alignment": {"file_id": str(f1.id)}},
            },
        ],
    }
    _assert_error(payload, workspace, user, "invalid_step_reference")


def test_invalid_parameter_rejected(workspace, user):
    f1, _ = _files(workspace)
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "parameters": {"threads": 99},
                "inputs": {"reads": [{"file_id": str(f1.id)}]},
            }
        ],
    }
    _assert_error(payload, workspace, user, "invalid_parameter")


def test_path_hint_mismatch_rejected(workspace, user):
    f1, _ = _files(workspace)
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "inputs": {"reads": [{"file_id": str(f1.id), "path": "data/wrong.fastq"}]},
            }
        ],
    }
    _assert_error(payload, workspace, user, "unresolved_file")


def test_not_integrated_tool_rejected(workspace, user):
    f1, f2 = _files(workspace)
    payload = {
        "goal": "assemble",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(_not_integrated_version().id),
                "inputs": {
                    "reads_1": {"file_id": str(f1.id)},
                    "reads_2": {"file_id": str(f2.id)},
                },
            }
        ],
    }
    _assert_error(payload, workspace, user, "tool_not_runnable")


def test_file_from_another_workspace_rejected(workspace, user):
    other = create_workspace(user, "Other")
    foreign = make_file(other, "data/foreign.fastq")
    payload = {
        "goal": "x",
        "steps": [
            {
                "id": "s1",
                "tool_version_id": str(tool_version("fastqc", "0.12.1").id),
                "inputs": {"reads": [{"file_id": str(foreign.id)}]},
            }
        ],
    }
    _assert_error(payload, workspace, user, "unresolved_file")


def test_approve_creates_run_and_steps(workspace, user):
    f1, f2 = _files(workspace)
    plan = create_plan(workspace, user, _fastqc_fastp_payload(workspace, f1, f2))
    run = approve_plan(plan, user)
    assert run.status == AnalysisRun.Status.QUEUED
    assert run.steps.count() == 2
    assert set(run.steps.values_list("step_key", "status")) == {
        ("s1", RunStep.Status.QUEUED),
        ("s2", RunStep.Status.QUEUED),
    }
    plan.refresh_from_db()
    assert plan.status == AnalysisPlan.Status.APPROVED


def test_approve_detects_file_size_change(workspace, user, workspace_root):
    f1, f2 = _files(workspace)
    plan = create_plan(workspace, user, _fastqc_fastp_payload(workspace, f1, f2))
    host = workspace_root / workspace.directory_name / f1.path
    host.write_bytes(host.read_bytes() + b"changed")
    with pytest.raises(PlanValidationError) as exc:
        approve_plan(plan, user)
    assert "file_changed" in {error["code"] for error in exc.value.errors}


def test_chained_plan_builds(workspace, user):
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
                "parameters": {"threads": 2},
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
    built = build_plan(workspace, user, payload)
    assert built["steps"][3]["input_paths"]["bam"] == [
        "results/align/r1.sorted.bam"
    ]
    assert built["steps"][3]["outputs"]["bam_index"] == [
        "results/align/r1.sorted.bam.bai"
    ]
