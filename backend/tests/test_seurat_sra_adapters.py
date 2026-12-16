from pathlib import Path

import pytest

from apps.runs import adapters
from apps.runs.models import RunStep
from apps.runs.plan_builder import build_plan, create_plan, approve_plan
from apps.runtime_service.services import claim_step, process_step
from services.paths import workspace_root

from .helpers import FakePodmanClient, files_for_step, make_file, tool_version

pytestmark = pytest.mark.django_db


def test_vendored_seurat_scripts_match_skill_sources():
    repo = Path(__file__).resolve().parents[2]
    skill_root = repo / "skills" / "hermes"
    vendored = Path(adapters.__file__).parent / "seurat_scripts"
    pairs = {
        "actions_1_to_3.R": "seurat_load_qc",
        "actions_4_to_5.R": "seurat_normalize_hvg",
        "action_5_hvg_report.R": "seurat_hvg_report",
        "action_6_7_integrate.R": "seurat_integrate_rpca",
        "action_8_9_cluster.R": "seurat_cluster",
        "action_10_annotate.R": "seurat_annotate",
    }
    for script, skill in pairs.items():
        assert (vendored / script).read_bytes() == (
            skill_root / skill / "scripts" / script
        ).read_bytes(), (
            f"{script} differs from the reviewed skill source; re-review and "
            "update the vendored copy together."
        )


def _seurat_inputs(workspace, conditions=("Control", "Treated")):
    rows = ["condition\tfeatures\tbarcodes\tmatrix"]
    file_refs = []
    for condition in conditions:
        features = make_file(workspace, f"data/{condition}_features.tsv.gz", b"gene\n")
        barcodes = make_file(workspace, f"data/{condition}_barcodes.tsv.gz", b"cell\n")
        matrix = make_file(workspace, f"data/{condition}_matrix.mtx.gz", b"%%MatrixMarket\n")
        file_refs.append((features, barcodes, matrix))
        rows.append(
            f"{condition}\t{features.path.split('/')[-1]}\t"
            f"{barcodes.path.split('/')[-1]}\t{matrix.path.split('/')[-1]}"
        )
    manifest = make_file(workspace, "data/samples.tsv", ("\n".join(rows) + "\n").encode())
    return manifest, file_refs


def _load_qc_payload(workspace):
    manifest, file_refs = _seurat_inputs(workspace)
    return {
        "goal": "Load and QC two conditions",
        "steps": [
            {
                "id": "load",
                "tool_version_id": str(tool_version("seurat", "1.2.0-load-qc").id),
                "parameters": {"min_cells": 2, "min_feat": 10},
                "inputs": {
                    "manifest": {"file_id": str(manifest.id)},
                    "features": [{"file_id": str(ref[0].id)} for ref in file_refs],
                    "barcodes": [{"file_id": str(ref[1].id)} for ref in file_refs],
                    "matrix": [{"file_id": str(ref[2].id)} for ref in file_refs],
                },
            }
        ],
    }


def test_seurat_manifest_outputs_and_command(workspace, user):
    built = build_plan(workspace, user, _load_qc_payload(workspace))
    step = built["steps"][0]
    assert step["outputs"]["qc_objects"] == [
        "data/Control_qc.rds",
        "data/Treated_qc.rds",
    ]
    assert step["outputs"]["session_info"] == ["data/sessionInfo_qc.txt"]
    assert step["network"] is False

    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == ["Rscript", "/data/actions_1_to_3.R"]
    assert command.mount_point == "/data"
    assert command.mount_subdir == "data"
    assert command.env["MIN_CELLS"] == "2"
    assert command.env["MIN_FEAT"] == "10"

    context = adapters.AdapterContext(
        workspace=workspace,
        parameters=step["parameters"],
        inputs=step["input_paths"],
        outputs=step["outputs"],
    )
    adapters.prepare(step["adapter"], context)
    host = workspace_root(workspace) / "data"
    assert (host / "actions_1_to_3.R").is_file()
    assert (host / "samples.tsv").read_text().startswith("condition\t")


def test_seurat_manifest_must_track_referenced_files(workspace, user):
    payload = _load_qc_payload(workspace)
    payload["steps"][0]["inputs"]["features"] = payload["steps"][0]["inputs"]["features"][:1]
    with pytest.raises(Exception) as exc:
        build_plan(workspace, user, payload)
    assert any(
        "not declared as features/barcodes/matrix inputs" in error["message"]
        for error in exc.value.errors
    )


def test_seurat_downstream_outputs_use_data_root(workspace, user):
    manifest, _ = _seurat_inputs(workspace)
    qc_objects = [
        make_file(workspace, f"data/{condition}_qc.rds", b"\x1f\x8b\x08\x00fake")
        for condition in ("Control", "Treated")
    ]
    norm = tool_version("seurat", "1.0.0-normalize-hvg")
    payload = {
        "goal": "Normalize",
        "steps": [
            {
                "id": "norm",
                "tool_version_id": str(norm.id),
                "inputs": {
                    "manifest": {"file_id": str(manifest.id)},
                    "qc_objects": [
                        {"file_id": str(ref.id)} for ref in qc_objects
                    ],
                },
            }
        ],
    }
    built = build_plan(workspace, user, payload)
    outputs = built["steps"][0]["outputs"]
    assert outputs["norm_objects"] == [
        "data/Control_norm.rds",
        "data/Treated_norm.rds",
    ]
    assert outputs["session_info"] == ["data/sessionInfo_norm.txt"]


def test_full_seurat_plan_chain_builds(workspace, user):
    manifest, file_refs = _seurat_inputs(workspace)
    markers = make_file(
        workspace,
        "data/markers.tsv",
        b"set\tgene\nT\tGENE10\nN\tGENE20\n",
    )
    steps = [
        {
            "id": "load",
            "tool_version_id": str(tool_version("seurat", "1.2.0-load-qc").id),
            "inputs": {
                "manifest": {"file_id": str(manifest.id)},
                "features": [{"file_id": str(ref[0].id)} for ref in file_refs],
                "barcodes": [{"file_id": str(ref[1].id)} for ref in file_refs],
                "matrix": [{"file_id": str(ref[2].id)} for ref in file_refs],
            },
        },
        {
            "id": "norm",
            "tool_version_id": str(tool_version("seurat", "1.0.0-normalize-hvg").id),
            "inputs": {
                "manifest": {"file_id": str(manifest.id)},
                "qc_objects": {"from_step": "load", "output": "qc_objects"},
            },
        },
        {
            "id": "hvg",
            "tool_version_id": str(tool_version("seurat", "1.0.0-hvg-report").id),
            "inputs": {
                "manifest": {"file_id": str(manifest.id)},
                "norm_objects": {"from_step": "norm", "output": "norm_objects"},
            },
        },
        {
            "id": "integrate",
            "tool_version_id": str(
                tool_version("seurat", "1.0.0-integrate-rpca").id
            ),
            "inputs": {
                "manifest": {"file_id": str(manifest.id)},
                "norm_objects": {"from_step": "norm", "output": "norm_objects"},
            },
        },
        {
            "id": "cluster",
            "tool_version_id": str(tool_version("seurat", "1.0.0-cluster").id),
            "inputs": {
                "integrated_object": {
                    "from_step": "integrate",
                    "output": "integrated_object",
                }
            },
        },
        {
            "id": "annotate",
            "tool_version_id": str(tool_version("seurat", "1.1.0-annotate").id),
            "inputs": {
                "clustered_object": {
                    "from_step": "cluster",
                    "output": "clustered_object",
                },
                "markers": {"file_id": str(markers.id)},
            },
        },
    ]
    built = build_plan(workspace, user, {"goal": "Full scRNA-seq", "steps": steps})
    assert built["steps"][-1]["outputs"]["annotated_object"] == [
        "data/integrated_annotated.rds"
    ]
    assert all(
        path.startswith("data/")
        for step in built["steps"]
        for paths in step["outputs"].values()
        for path in paths
    )


def test_seurat_untrusted_manifest_path_rejected(workspace, user):
    manifest, file_refs = _seurat_inputs(workspace)
    bad_manifest = make_file(
        workspace,
        "data/bad_samples.tsv",
        b"condition\tfeatures\tbarcodes\tmatrix\nControl\t../../etc/passwd\tb\tm\n",
    )
    payload = _load_qc_payload(workspace)
    payload["steps"][0]["inputs"]["manifest"] = {"file_id": str(bad_manifest.id)}
    with pytest.raises(Exception) as exc:
        build_plan(workspace, user, payload)
    assert any(
        "Unsafe manifest path" in error["message"] for error in exc.value.errors
    )


def test_cluster_and_annotate_prepare_without_manifest(workspace, user):
    integrated = make_file(workspace, "data/integrated.rds", b"\x1f\x8b\x08\x00fake")
    clustered = make_file(
        workspace, "data/integrated_clustered.rds", b"\x1f\x8b\x08\x00fake"
    )
    markers = make_file(workspace, "data/markers.tsv", b"set\tgene\nT\tG1\n")

    cluster_payload = {
        "goal": "Cluster",
        "steps": [
            {
                "id": "cluster",
                "tool_version_id": str(tool_version("seurat", "1.0.0-cluster").id),
                "inputs": {"integrated_object": {"file_id": str(integrated.id)}},
            }
        ],
    }
    cluster = build_plan(workspace, user, cluster_payload)["steps"][0]
    adapters.prepare(
        "seurat_cluster",
        adapters.AdapterContext(
            workspace=workspace,
            parameters=cluster["parameters"],
            inputs=cluster["input_paths"],
            outputs=cluster["outputs"],
        ),
    )

    annotate_payload = {
        "goal": "Annotate",
        "steps": [
            {
                "id": "annotate",
                "tool_version_id": str(tool_version("seurat", "1.1.0-annotate").id),
                "inputs": {
                    "clustered_object": {"file_id": str(clustered.id)},
                    "markers": {"file_id": str(markers.id)},
                },
            }
        ],
    }
    annotate = build_plan(workspace, user, annotate_payload)["steps"][0]
    adapters.prepare(
        "seurat_annotate",
        adapters.AdapterContext(
            workspace=workspace,
            parameters=annotate["parameters"],
            inputs=annotate["input_paths"],
            outputs=annotate["outputs"],
        ),
    )
    data = workspace_root(workspace) / "data"
    assert (data / "action_8_9_cluster.R").is_file()
    assert (data / "action_10_annotate.R").is_file()
    assert (data / "markers.tsv").is_file()


def test_geo_listing_filters_unsafe_and_external_links(monkeypatch):
    url = adapters._geo_suppl_url("GSM5821748")
    html = (
        b'<a href="GSM5821748_con_features.tsv.gz">features</a>'
        b'<a href="GSM5821748_con_matrix.mtx.gz">matrix</a>'
        b'<a href="../evil.gz">bad</a>'
        b'<a href="/geo/absolute.gz">absolute</a>'
        b'<a href="https://www.hhs.gov/policy">external</a>'
        b'<a href="notes.txt">notes</a>'
    )

    class FakeResponse:
        status = 200

        def geturl(self):
            return url

        def read(self, _limit):
            return html

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(adapters, "urlopen", lambda request, timeout: FakeResponse())
    assert adapters._geo_list_files("GSM5821748") == [
        "GSM5821748_con_features.tsv.gz",
        "GSM5821748_con_matrix.mtx.gz",
    ]


def _geo_payload():
    return {
        "goal": "Download GEO sample",
        "steps": [
            {
                "id": "geo",
                "tool_version_id": str(tool_version("geo", "1.1.0-download").id),
                "parameters": {"accession": "GSM5821748"},
                "inputs": {},
            }
        ],
    }


def _mock_geo_files(monkeypatch):
    names = [
        "GSM5821748_con_features.tsv.gz",
        "GSM5821748_con_barcodes.tsv.gz",
        "GSM5821748_con_matrix.mtx.gz",
    ]
    monkeypatch.setattr(adapters, "_geo_list_files", lambda accession: names)
    return names


def test_geo_plan_uses_dynamic_listing(workspace, user, monkeypatch):
    names = _mock_geo_files(monkeypatch)
    built = build_plan(workspace, user, _geo_payload())
    step = built["steps"][0]
    assert step["network"] is True
    assert step["outputs"]["downloaded_files"] == [
        f"data/geo/GSM5821748/{name}" for name in names
    ]
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[:3] == [
        "python",
        "-c",
        adapters.GEO_DOWNLOAD_SCRIPT,
    ]
    assert command.argv[3] == adapters._geo_suppl_url("GSM5821748")
    assert command.argv[4] == "/workspace/data/geo/GSM5821748"
    assert command.argv[5:] == names

    adapters.prepare(
        "geo_download",
        adapters.AdapterContext(
            workspace=workspace,
            parameters=step["parameters"],
            inputs=step["input_paths"],
            outputs=step["outputs"],
        ),
    )
    assert (workspace_root(workspace) / "data/geo/GSM5821748").is_dir()


def test_geo_invalid_accession_rejected(workspace, user):
    payload = _geo_payload()
    payload["steps"][0]["parameters"]["accession"] = "../../etc"
    with pytest.raises(Exception) as exc:
        build_plan(workspace, user, payload)
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_geo_can_feed_seurat_load(workspace, user, monkeypatch):
    _mock_geo_files(monkeypatch)
    manifest = make_file(
        workspace,
        "data/samples.tsv",
        (
            "condition\tfeatures\tbarcodes\tmatrix\n"
            "Control\tgeo/GSM5821748/GSM5821748_con_features.tsv.gz\t"
            "geo/GSM5821748/GSM5821748_con_barcodes.tsv.gz\t"
            "geo/GSM5821748/GSM5821748_con_matrix.mtx.gz\n"
        ).encode(),
    )
    payload = {
        "goal": "GEO to Seurat",
        "steps": [
            _geo_payload()["steps"][0],
            {
                "id": "load",
                "tool_version_id": str(tool_version("seurat", "1.2.0-load-qc").id),
                "inputs": {
                    "manifest": {"file_id": str(manifest.id)},
                    "features": {"from_step": "geo", "output": "downloaded_files"},
                    "barcodes": {"from_step": "geo", "output": "downloaded_files"},
                    "matrix": {"from_step": "geo", "output": "downloaded_files"},
                },
            },
        ],
    }
    built = build_plan(workspace, user, payload)
    assert built["steps"][1]["outputs"]["qc_objects"] == ["data/Control_qc.rds"]


def test_geo_runtime_downloads_and_validates(workspace, user, monkeypatch):
    _mock_geo_files(monkeypatch)
    run = approve_plan(create_plan(workspace, user, _geo_payload()), user)
    step = claim_step()
    client = FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files_for_step(step),
    )
    process_step(step.id, client)

    step.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)
    assert step.network is True
    assert client.runs[0]["mount_point"] == "/workspace"
    assert run.artifacts.count() == 3
    assert all(
        path.startswith("data/geo/GSM5821748/")
        for path in run.artifacts.values_list("path", flat=True)
    )


def test_sra_prefetch_and_fasterq_plan(workspace, user):
    prefetch = tool_version("sra-toolkit", "3.2.1-prefetch")
    paired = tool_version("sra-toolkit", "3.2.1-fasterq-paired")
    payload = {
        "goal": "Download and convert a run",
        "steps": [
            {
                "id": "download",
                "tool_version_id": str(prefetch.id),
                "parameters": {"accession": "SRR15536067"},
                "inputs": {},
            },
            {
                "id": "dump",
                "tool_version_id": str(paired.id),
                "parameters": {"accession": "SRR15536067", "threads": 2},
                "inputs": {
                    "sra_archive": {
                        "from_step": "download",
                        "output": "sra_archive",
                    }
                },
            },
        ],
    }
    built = build_plan(workspace, user, payload)
    assert built["steps"][0]["network"] is True
    assert built["steps"][0]["outputs"]["sra_archive"] == [
        "data/sra/SRR15536067/SRR15536067.sra"
    ]
    assert built["steps"][1]["outputs"] == {
        "fastq_1": ["data/sra/SRR15536067/fastq/SRR15536067_1.fastq"],
        "fastq_2": ["data/sra/SRR15536067/fastq/SRR15536067_2.fastq"],
    }
    command = adapters.build_command(
        "sra_fasterq_paired",
        built["steps"][1]["parameters"],
        built["steps"][1]["input_paths"],
        built["steps"][1]["outputs"],
    )
    assert command.argv[0] == "fasterq-dump"
    assert "--split-3" in command.argv
    assert "/workspace/data/sra/SRR15536067/SRR15536067.sra" in command.argv


def test_sra_invalid_accession_rejected(workspace, user):
    prefetch = tool_version("sra-toolkit", "3.2.1-prefetch")
    payload = {
        "goal": "Bad accession",
        "steps": [
            {
                "id": "download",
                "tool_version_id": str(prefetch.id),
                "parameters": {"accession": "../../etc/passwd"},
                "inputs": {},
            }
        ],
    }
    with pytest.raises(Exception) as exc:
        build_plan(workspace, user, payload)
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_runtime_uses_data_mount_and_env_for_seurat(workspace, user):
    run = approve_plan(create_plan(workspace, user, _load_qc_payload(workspace)), user)
    step = claim_step()
    assert step is not None
    client = FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files_for_step(step),
    )
    process_step(step.id, client)

    step.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)
    assert run.artifacts.count() == 3
    assert client.runs[0]["mount_point"] == "/data"
    assert client.runs[0]["mount_subdir"] == "data"
    assert client.runs[0]["env"]["MIN_CELLS"] == "2"


def test_runtime_sra_prefetch_registers_archive(workspace, user):
    prefetch = tool_version("sra-toolkit", "3.2.1-prefetch")
    payload = {
        "goal": "Prefetch",
        "steps": [
            {
                "id": "download",
                "tool_version_id": str(prefetch.id),
                "parameters": {"accession": "SRR15536067"},
                "inputs": {},
            }
        ],
    }
    run = approve_plan(create_plan(workspace, user, payload), user)
    step = claim_step()
    client = FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files_for_step(step),
    )
    process_step(step.id, client)

    step.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)
    assert step.network is True
    assert client.runs[0]["mount_point"] == "/workspace"
    assert run.artifacts.get().path == "data/sra/SRR15536067/SRR15536067.sra"
