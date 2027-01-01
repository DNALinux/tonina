from types import SimpleNamespace

import pytest

from apps.runs import adapters
from apps.runs.models import RunStep
from apps.runs.plan_builder import PlanValidationError, approve_plan, build_plan, create_plan
from apps.runtime_service.services import claim_step, process_step

from .helpers import FakePodmanClient, files_for_step, make_file, tool_version

pytestmark = pytest.mark.django_db


def _step(version, inputs=None, parameters=None, step_id="s1"):
    step = {
        "id": step_id,
        "tool_version_id": str(tool_version("pydock", version).id),
        "inputs": inputs or {},
    }
    if parameters is not None:
        step["parameters"] = parameters
    return step


def _build(workspace, user, version, inputs=None, parameters=None):
    return build_plan(
        workspace,
        user,
        {"goal": "pyDOCK operation", "steps": [_step(version, inputs, parameters)]},
    )


def _pdb(workspace, name, content=b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n"):
    return make_file(workspace, name, content)


def test_pydock_catalog_exposes_operations():
    versions = {
        version.version: version
        for version in tool_version("pydock", "0.9.0-blastermaster").tool.versions.all()
    }
    expected = {
        "0.9.0-blastermaster": ("pydock_blastermaster", False),
        "0.9.0-ligand-build": ("pydock_ligand_build", False),
        "0.9.0-dock": ("pydock_dock", False),
        "0.9.0-score": ("pydock_score", False),
        "0.9.0-zinc-query": ("pydock_zinc_query", True),
    }
    for version, (adapter, network) in expected.items():
        assert version in versions
        assert versions[version].adapter == adapter
        assert versions[version].network is network
        assert versions[version].support_status == "available"
        assert versions[version].image_repository == "dnalinux/pydock"
        assert versions[version].image_tag == "0.9.0-pip"
        assert versions[version].image_digest.startswith("sha256:")
    tool = versions["0.9.0-blastermaster"].tool
    assert tool.slug == "pydock"
    assert "DOCK 3.8" in tool.description


def test_blastermaster_plan_and_command(workspace, user):
    receptor = _pdb(workspace, "data/rec.pdb")
    ligand = _pdb(workspace, "data/xtal-lig.pdb")
    step = _build(
        workspace,
        user,
        "0.9.0-blastermaster",
        {
            "receptor": {"file_id": str(receptor.id)},
            "ligand": {"file_id": str(ligand.id)},
        },
        {"job_name": "bm", "keep_het": "ZN MG"},
    )["steps"][0]
    assert step["outputs"]["config"] == [
        "results/pydock/bm/blastermaster_config.yaml"
    ]
    assert "results/pydock/bm/dockfiles/INDOCK" in step["outputs"]["dockfiles"]
    assert "results/pydock/bm/dockfiles/settings.yaml" in step["outputs"]["dockfiles"]
    assert len(step["outputs"]["dockfiles"]) == 13
    assert step["outputs"]["visualization"] == [
        f"results/pydock/bm/visualization/{name}"
        for name in adapters._PYDOCK_VISUALIZATION
    ]
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "pydock",
        "blastermaster",
        "run",
        "/workspace/results/pydock/bm",
        "--rec",
        "/workspace/data/rec.pdb",
        "--lig",
        "/workspace/data/xtal-lig.pdb",
        "--keep-het",
        "ZN",
        "MG",
    ]


def test_ligand_build_from_file_and_smiles(workspace, user):
    smiles = make_file(workspace, "data/ligands.smi", b"CC(=O)Nc1ccc(O)cc1 apap\n")
    from_file = _build(
        workspace,
        user,
        "0.9.0-ligand-build",
        {"smiles_file": {"file_id": str(smiles.id)}},
        {"threads": 2, "as_is": True},
    )["steps"][0]
    assert from_file["outputs"] == {
        "ligand_library": ["results/pydock/ligands/ligands.db2.gz"]
    }
    command = adapters.build_command(
        from_file["adapter"],
        from_file["parameters"],
        from_file["input_paths"],
        from_file["outputs"],
    )
    assert command.argv == [
        "pydock",
        "ligand",
        "build",
        "/workspace/data/ligands.smi",
        "-o",
        "/workspace/results/pydock/ligands/ligands.db2.gz",
        "--pH",
        "7.4",
        "-j",
        "2",
        "--as-is",
    ]

    from_smiles = _build(
        workspace,
        user,
        "0.9.0-ligand-build",
        {},
        {"smiles": "CC(=O)Nc1ccc(O)cc1", "name": "apap", "pH": 7.0},
    )["steps"][0]
    assert from_smiles["outputs"] == {
        "ligand_library": ["results/pydock/ligands/apap.db2.gz"]
    }
    command = adapters.build_command(
        from_smiles["adapter"],
        from_smiles["parameters"],
        from_smiles["input_paths"],
        from_smiles["outputs"],
    )
    assert command.argv == [
        "pydock",
        "ligand",
        "build",
        "CC(=O)Nc1ccc(O)cc1",
        "-o",
        "/workspace/results/pydock/ligands/apap.db2.gz",
        "--pH",
        "7.0",
        "-j",
        "1",
        "--name",
        "apap",
    ]


def test_dock_chain_from_blastermaster_and_ligand_build(workspace, user):
    receptor = _pdb(workspace, "data/rec.pdb")
    ligand = _pdb(workspace, "data/xtal-lig.pdb")
    smiles = make_file(workspace, "data/ligands.smi", b"CC(=O)Nc1ccc(O)cc1 apap\n")
    blaster = _step(
        "0.9.0-blastermaster",
        {
            "receptor": {"file_id": str(receptor.id)},
            "ligand": {"file_id": str(ligand.id)},
        },
        step_id="bm",
    )
    build = _step(
        "0.9.0-ligand-build",
        {"smiles_file": {"file_id": str(smiles.id)}},
        step_id="lig",
    )
    dock = _step(
        "0.9.0-dock",
        {
            "dockfiles": {"from_step": "bm", "output": "dockfiles"},
            "ligands": {"from_step": "lig", "output": "ligand_library"},
        },
        {"output_name": "screen", "threads": 4, "engine": "fortran"},
        step_id="dock",
    )
    built = build_plan(
        workspace, user, {"goal": "Dock", "steps": [blaster, build, dock]}
    )
    dock_built = built["steps"][2]
    assert dock_built["outputs"] == {
        "scores": ["results/pydock/screen/scores.csv.gz"],
        "poses": ["results/pydock/screen/poses.mol2.gz"],
        "progress": ["results/pydock/screen/progress.tsv"],
    }
    command = adapters.build_command(
        dock_built["adapter"],
        dock_built["parameters"],
        dock_built["input_paths"],
        dock_built["outputs"],
    )
    assert command.argv == [
        "pydock",
        "dock",
        "/workspace/results/pydock/setup/dockfiles",
        "/workspace/results/pydock/ligands/ligands.db2.gz",
        "-o",
        "/workspace/results/pydock/screen",
        "-j",
        "4",
        "--engine",
        "fortran",
    ]


def test_score_and_zinc_query_plans(workspace, user):
    receptor = _pdb(workspace, "data/rec.pdb")
    ligand = _pdb(workspace, "data/xtal-lig.pdb")
    pose = make_file(workspace, "data/pose.mol2", b"@<TRIPOS>MOLECULE\napap\n")
    db2 = make_file(workspace, "data/apap.db2.gz", b"\x1f\x8b\x08\x00fake")
    blaster = _step(
        "0.9.0-blastermaster",
        {
            "receptor": {"file_id": str(receptor.id)},
            "ligand": {"file_id": str(ligand.id)},
        },
        step_id="bm",
    )
    score = _step(
        "0.9.0-score",
        {
            "dockfiles": {"from_step": "bm", "output": "dockfiles"},
            "pose": {"file_id": str(pose.id)},
            "db2": {"file_id": str(db2.id)},
        },
        {"output_name": "rescore"},
        step_id="score",
    )
    built = build_plan(workspace, user, {"goal": "Score", "steps": [blaster, score]})
    score_built = built["steps"][1]
    assert score_built["outputs"] == {
        "scores": ["results/pydock/rescore.csv"]
    }
    command = adapters.build_command(
        score_built["adapter"],
        score_built["parameters"],
        score_built["input_paths"],
        score_built["outputs"],
    )
    assert command.argv == [
        "pydock",
        "score",
        "/workspace/results/pydock/setup/dockfiles",
        "/workspace/data/pose.mol2",
        "--db2",
        "/workspace/data/apap.db2.gz",
        "-o",
        "/workspace/results/pydock/rescore.csv",
    ]

    zinc = _build(
        workspace,
        user,
        "0.9.0-zinc-query",
        {},
        {
            "in_stock": True,
            "hac_min": 17,
            "hac_max": 20,
            "logp_min": 1,
            "logp_max": 2,
            "charge": "-1 0 1",
            "format": "db2",
            "refresh": True,
        },
    )["steps"][0]
    assert zinc["outputs"] == {
        "bundles": ["results/pydock/zinc_bundles.txt"]
    }
    assert zinc["network"] is True
    command = adapters.build_command(
        zinc["adapter"], zinc["parameters"], zinc["input_paths"], zinc["outputs"]
    )
    assert command.argv == [
        "pydock",
        "zinc",
        "query",
        "--in-stock",
        "--hac",
        "17",
        "20",
        "--logp",
        "1",
        "2",
        "--charge",
        "-1",
        "0",
        "1",
        "--format",
        "db2",
        "--source",
        "aws",
        "--refresh",
        "-o",
        "/workspace/results/pydock/zinc_bundles.txt",
    ]


def test_invalid_pydock_inputs_and_parameters(workspace, user):
    notes = make_file(workspace, "data/notes.txt", b"not a pdb\n")
    receptor = _pdb(workspace, "data/rec.pdb")
    ligand = _pdb(workspace, "data/xtal-lig.pdb")
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-blastermaster",
            {
                "receptor": {"file_id": str(notes.id)},
                "ligand": {"file_id": str(ligand.id)},
            },
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-ligand-build",
            {"smiles_file": {"file_id": str(notes.id)}},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-ligand-build",
            {},
            {"smiles": "CC", "name": "bad name!"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    # A valid literal SMILES with no slot is accepted; both sources are not.
    step = {
        "id": "lig",
        "tool_version_id": str(tool_version("pydock", "0.9.0-ligand-build").id),
        "parameters": {"smiles": "CC"},
        "inputs": {},
    }
    assert build_plan(workspace, user, {"goal": "Lig", "steps": [step]})

    smiles = make_file(workspace, "data/ligands.smi", b"CC apap\n")
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-ligand-build",
            {"smiles_file": {"file_id": str(smiles.id)}},
            {"smiles": "CC"},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-zinc-query",
            {},
            {"hac_min": 20, "logp_min": 1},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "0.9.0-zinc-query",
            {},
            {"charge": "nine"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    blaster = _step(
        "0.9.0-blastermaster",
        {
            "receptor": {"file_id": str(receptor.id)},
            "ligand": {"file_id": str(ligand.id)},
        },
        step_id="bm",
    )
    bad_ligand = make_file(workspace, "data/notes.csv", b"not a ligand\n")
    bad_dock = _step(
        "0.9.0-dock",
        {
            "dockfiles": {"from_step": "bm", "output": "dockfiles"},
            "ligands": {"file_id": str(bad_ligand.id)},
        },
        step_id="dock",
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, {"goal": "Bad dock", "steps": [blaster, bad_dock]})
    assert "output_contract" in {error["code"] for error in exc.value.errors}


def test_all_pydock_validators_accept_expected_outputs(workspace):
    cases = [
        (
            "pydock_blastermaster",
            {
                "config": ["results/pydock/setup/blastermaster_config.yaml"],
                "dockfiles": [
                    f"results/pydock/setup/dockfiles/{name}"
                    for name in adapters._PYDOCK_DOCKFILES
                ],
                "visualization": [
                    f"results/pydock/setup/visualization/{name}"
                    for name in adapters._PYDOCK_VISUALIZATION
                ],
            },
        ),
        (
            "pydock_ligand_build",
            {"ligand_library": ["results/pydock/ligands/ligands.db2.gz"]},
        ),
        (
            "pydock_dock",
            {
                "scores": ["results/pydock/docking_output/scores.csv.gz"],
                "poses": ["results/pydock/docking_output/poses.mol2.gz"],
                "progress": ["results/pydock/docking_output/progress.tsv"],
            },
        ),
        ("pydock_score", {"scores": ["results/pydock/scored_poses.csv"]}),
        ("pydock_zinc_query", {"bundles": ["results/pydock/zinc_bundles.txt"]}),
    ]
    for adapter, outputs in cases:
        fake_step = SimpleNamespace(
            tool_version=SimpleNamespace(adapter=adapter),
            outputs=outputs,
        )
        for path, content in files_for_step(fake_step).items():
            make_file(workspace, path, content)
        checks = adapters.validate_outputs(adapter, workspace, outputs)
        assert adapters.validation_ok(checks), (adapter, outputs, checks)


def test_pydock_runtime_chain_registers_artifacts(workspace, user):
    receptor = _pdb(workspace, "data/rec.pdb")
    ligand = _pdb(workspace, "data/xtal-lig.pdb")
    smiles = make_file(workspace, "data/ligands.smi", b"CC(=O)Nc1ccc(O)cc1 apap\n")
    payload = {
        "goal": "Prepare, build and dock",
        "steps": [
            _step(
                "0.9.0-blastermaster",
                {
                    "receptor": {"file_id": str(receptor.id)},
                    "ligand": {"file_id": str(ligand.id)},
                },
                step_id="bm",
            ),
            _step(
                "0.9.0-ligand-build",
                {"smiles_file": {"file_id": str(smiles.id)}},
                step_id="lig",
            ),
            _step(
                "0.9.0-dock",
                {
                    "dockfiles": {"from_step": "bm", "output": "dockfiles"},
                    "ligands": {"from_step": "lig", "output": "ligand_library"},
                },
                step_id="dock",
            ),
        ],
    }
    run = approve_plan(create_plan(workspace, user, payload), user)
    for _ in range(3):
        step = claim_step()
        assert step is not None
        client = FakePodmanClient(
            digest=step.tool_version.image_digest,
            files=files_for_step(step),
        )
        process_step(step.id, client)
        step.refresh_from_db()
        assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)

    paths = set(run.artifacts.values_list("path", flat=True))
    assert "results/pydock/setup/dockfiles/INDOCK" in paths
    assert "results/pydock/ligands/ligands.db2.gz" in paths
    assert "results/pydock/docking_output/scores.csv.gz" in paths
    from apps.runs.references import references_for_steps

    references = references_for_steps(run.steps.all())
    assert references[0]["name"] == "DNALinux Tonina"
    assert references[1]["name"] == "pydock"
    assert "pyDOCK" in references[1]["citation"]
    assert references[-1]["name"] == "OmicsContainers"
