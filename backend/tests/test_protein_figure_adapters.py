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
        "tool_version_id": str(tool_version("protein-figure", version).id),
        "inputs": inputs or {},
    }
    if parameters is not None:
        step["parameters"] = parameters
    return step


def _build(workspace, user, version, inputs=None, parameters=None):
    return build_plan(
        workspace,
        user,
        {"goal": "Protein figure", "steps": [_step(version, inputs, parameters)]},
    )


def _pdb(workspace, name="data/1AY7.pdb"):
    return make_file(
        workspace,
        name,
        b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n",
    )


def test_protein_figure_catalog_exposes_operations():
    versions = {
        version.version: version
        for version in tool_version("protein-figure", "1.0.0-render").tool.versions.all()
    }
    expected = {
        "1.0.0-render": ("protein_figure_render", False),
        "1.0.0-highlight": ("protein_figure_highlight", False),
    }
    for version, (adapter, network) in expected.items():
        assert version in versions
        assert versions[version].adapter == adapter
        assert versions[version].network is network
        assert versions[version].support_status == "available"
        assert versions[version].image_repository == "dnalinux/protein-figure-skill"
        assert versions[version].image_tag == "a5208c1"
        assert versions[version].image_digest.startswith("sha256:ca57454c")
    tool = versions["1.0.0-render"].tool
    assert tool.slug == "protein-figure"
    assert "PyMOL" in tool.description


def test_render_plan_and_command(workspace, user):
    structure = _pdb(workspace)
    step = _build(
        workspace,
        user,
        "1.0.0-render",
        {"structure": {"file_id": str(structure.id)}},
    )["steps"][0]
    assert step["outputs"] == {
        "figure": ["results/protein_figure/structure.png"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "protein-figure",
        "python",
        "-c",
        adapters.PROTEIN_FIGURE_SCRIPT,
        "render",
        "/workspace/data/1AY7.pdb",
        "/workspace/results/protein_figure/structure.png",
        "cartoon",
        "chain",
        "white",
        "",
        "1600",
        "1600",
        "300",
        "0.5",
        "",
        "red",
        "0",
    ]

    custom = _build(
        workspace,
        user,
        "1.0.0-render",
        {"structure": {"file_id": str(structure.id)}},
        {
            "output_name": "chain_a",
            "style": "surface",
            "color_by": "secondary_structure",
            "background": "black",
            "selection": "chain A",
            "surface_transparency": 0.3,
            "width": 1200,
            "height": 800,
            "dpi": 150,
        },
    )["steps"][0]
    assert custom["outputs"] == {
        "figure": ["results/protein_figure/chain_a.png"]
    }
    command = adapters.build_command(
        custom["adapter"], custom["parameters"], custom["input_paths"], custom["outputs"]
    )
    assert command.argv == [
        "protein-figure",
        "python",
        "-c",
        adapters.PROTEIN_FIGURE_SCRIPT,
        "render",
        "/workspace/data/1AY7.pdb",
        "/workspace/results/protein_figure/chain_a.png",
        "surface",
        "secondary_structure",
        "black",
        "chain A",
        "1200",
        "800",
        "150",
        "0.3",
        "",
        "red",
        "0",
    ]


def test_highlight_plan_and_command(workspace, user):
    structure = _pdb(workspace, "data/complex.cif")
    step = _build(
        workspace,
        user,
        "1.0.0-highlight",
        {"structure": {"file_id": str(structure.id)}},
        {
            "output_name": "active",
            "selection": "chain A and resi 45+67",
            "highlight_color": "orange",
            "environment_radius": 5,
            "style": "cartoon_surface",
            "color_by": "gray",
            "background": "transparent",
            "surface_transparency": 0.4,
            "width": 1000,
        },
    )["steps"][0]
    assert step["outputs"] == {
        "figure": ["results/protein_figure/active.png"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "protein-figure",
        "python",
        "-c",
        adapters.PROTEIN_FIGURE_SCRIPT,
        "highlight",
        "/workspace/data/complex.cif",
        "/workspace/results/protein_figure/active.png",
        "cartoon_surface",
        "gray",
        "transparent",
        "",
        "1000",
        "1600",
        "300",
        "0.4",
        "chain A and resi 45+67",
        "orange",
        "5.0",
    ]


def test_invalid_protein_figure_inputs_and_parameters(workspace, user):
    notes = make_file(workspace, "data/notes.txt", b"not a structure\n")
    structure = _pdb(workspace)
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-render",
            {"structure": {"file_id": str(notes.id)}},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-highlight",
            {"structure": {"file_id": str(structure.id)}},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-highlight",
            {"structure": {"file_id": str(structure.id)}},
            {"selection": "chain A; quit"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-render",
            {"structure": {"file_id": str(structure.id)}},
            {"style": "blob"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-render",
            {"structure": {"file_id": str(structure.id)}},
            {"width": 100},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.0.0-highlight",
            {"structure": {"file_id": str(structure.id)}},
            {"selection": "chain A", "highlight_color": "teal"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_all_protein_figure_validators_accept_expected_outputs(workspace):
    for adapter in ("protein_figure_render", "protein_figure_highlight"):
        outputs = {"figure": ["results/protein_figure/structure.png"]}
        fake_step = SimpleNamespace(
            tool_version=SimpleNamespace(adapter=adapter),
            outputs=outputs,
        )
        for path, content in files_for_step(fake_step).items():
            make_file(workspace, path, content)
        checks = adapters.validate_outputs(adapter, workspace, outputs)
        assert adapters.validation_ok(checks), (adapter, checks)

        make_file(workspace, "results/protein_figure/broken.png", b"not a png")
        checks = adapters.validate_outputs(
            adapter, workspace, {"figure": ["results/protein_figure/broken.png"]}
        )
        assert not adapters.validation_ok(checks)


def test_protein_figure_script_is_valid_python():
    compile(adapters.PROTEIN_FIGURE_SCRIPT, "protein_figure", "exec")


def test_protein_figure_runtime_chain_registers_artifacts(workspace, user):
    structure = _pdb(workspace)
    payload = {
        "goal": "Render and highlight a protein",
        "steps": [
            _step(
                "1.0.0-render",
                {"structure": {"file_id": str(structure.id)}},
                {"output_name": "overview"},
                step_id="render",
            ),
            _step(
                "1.0.0-highlight",
                {"structure": {"file_id": str(structure.id)}},
                {"output_name": "site", "selection": "chain A and resi 1"},
                step_id="highlight",
            ),
        ],
    }
    run = approve_plan(create_plan(workspace, user, payload), user)
    for _ in range(2):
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
    assert "results/protein_figure/overview.png" in paths
    assert "results/protein_figure/site.png" in paths

    from apps.runs.references import references_for_steps

    references = references_for_steps(run.steps.all())
    assert references[0]["name"] == "DNALinux Tonina"
    assert references[1]["name"] == "protein_figure"
    assert "PyMOL-PUB" in references[1]["citation"]
    assert references[-1]["name"] == "OmicsContainers"
