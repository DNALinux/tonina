from pathlib import Path

import pytest

from apps.runs import adapters
from apps.runs.plan_builder import build_plan
from apps.runs.references import skill_for_step
from services.paths import workspace_root

from .helpers import make_file, tool_version

pytestmark = pytest.mark.django_db

HDF5 = b"\x89HDF\r\n\x1a\nrest"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00\x00\x00\x02" * 2


def _plan(workspace, user, version, files, parameters=None):
    built = build_plan(
        workspace,
        user,
        {
            "goal": "QC one sample",
            "steps": [
                {
                    "id": "qc",
                    "tool_version_id": str(tool_version("single-cell-rna-qc", version).id),
                    "parameters": parameters or {},
                    "inputs": {
                        slot: {"file_id": str(make_file(workspace, path).id)}
                        for slot, path in files.items()
                    },
                }
            ],
        },
    )
    return built["steps"][0]


def _argv(step):
    return adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    ).argv


def _option(argv, name):
    return argv[argv.index(name) + 1]


def test_vendored_script_matches_the_skill():
    repo = Path(__file__).resolve().parents[2]
    vendored = Path(adapters.__file__).parent / "scrna_qc_scripts" / "run_qc.py"
    source = repo / "skills/hermes/single_cell_rna_qc/scripts/run_qc.py"
    assert vendored.read_bytes() == source.read_bytes()


def test_h5_plan_outputs_and_command(workspace, user):
    step = _plan(
        workspace, user, "1.0.1-h5", {"counts": "data/pbmc 1.h5"}, {"mt_threshold": 12.5}
    )
    folder = "results/single_cell_rna_qc/pbmc_1"
    assert step["outputs"]["filtered"] == [f"{folder}/pbmc_1_filtered.h5ad"]
    assert step["outputs"]["annotated"] == [f"{folder}/pbmc_1_with_qc.h5ad"]
    assert len(step["outputs"]["qc_plots"]) == 3
    assert step["network"] is False
    argv = _argv(step)
    assert argv[:2] == ["/opt/scrna-qc/bin/python3", "-c"]
    assert _option(argv, "--input") == "/workspace/data/pbmc 1.h5"
    assert _option(argv, "--sample") == "pbmc_1"
    assert _option(argv, "--output-dir") == f"/workspace/{folder}"
    assert _option(argv, "--mt-threshold") == "12.5"
    assert _option(argv, "--mad-mt") == "3"


def test_10x_files_plan_names_results_after_the_sample(workspace, user):
    files = {
        "features": "data/GSM1_con_features.tsv.gz",
        "barcodes": "data/GSM1_con_barcodes.tsv.gz",
        "matrix": "data/GSM1_con_matrix.mtx.gz",
    }
    step = _plan(workspace, user, "1.0.1-10x-mtx", files)
    assert step["outputs"]["filtered"] == [
        "results/single_cell_rna_qc/GSM1_con/GSM1_con_filtered.h5ad"
    ]
    argv = _argv(step)
    assert "--input" not in argv
    assert _option(argv, "--matrix") == "/workspace/data/GSM1_con_matrix.mtx.gz"

    named = _plan(workspace, user, "1.0.1-10x-mtx", files, {"sample_name": "control"})
    assert _option(_argv(named), "--sample") == "control"


@pytest.mark.parametrize(
    "path, parameters",
    [
        ("data/counts.csv", {}),
        ("data/a.h5", {"mt_pattern": "^MT-"}),
        ("data/a.h5", {"mt_pattern": "--help"}),
        ("data/a.h5", {"sample_name": "../up"}),
    ],
)
def test_unusable_inputs_and_parameters_are_refused(workspace, user, path, parameters):
    with pytest.raises(Exception) as exc:
        _plan(workspace, user, "1.0.1-h5", {"counts": path}, parameters)
    assert exc.value.errors


def test_outputs_are_validated(workspace, user):
    step = _plan(workspace, user, "1.0.1-h5", {"counts": "data/a.h5ad"})
    for paths in step["outputs"].values():
        for path in paths:
            make_file(workspace, path, HDF5 if path.endswith(".h5ad") else PNG)

    def valid():
        return adapters.validation_ok(
            adapters.validate_outputs(step["adapter"], workspace, step["outputs"])
        )

    assert valid()
    (workspace_root(workspace) / step["outputs"]["filtered"][0]).write_bytes(b"not hdf5")
    assert not valid()


@pytest.mark.parametrize("version", ["1.0.1-h5", "1.0.1-10x-mtx"])
def test_runs_cite_the_skill(version):
    class Step:
        tool_version = None

    Step.tool_version = tool_version("single-cell-rna-qc", version)
    assert skill_for_step(Step) == "single_cell_rna_qc"
