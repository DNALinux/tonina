import gzip

import pytest

from apps.runs import adapters
from apps.runs.models import RunStep
from apps.runs.plan_builder import (
    PlanValidationError,
    approve_plan,
    build_plan,
    create_plan,
)
from apps.runtime_service.services import claim_step, process_step
from services.paths import workspace_root

from .helpers import FakePodmanClient, files_for_step, make_file, tool_version

pytestmark = pytest.mark.django_db


def _structures(workspace):
    query = make_file(workspace, "data/query.cif", b"data_query\n")
    target = make_file(workspace, "data/target.pdb", b"ATOM query target\n")
    return query, target


def _pdb(chain: str) -> bytes:
    return (
        f"ATOM      1  CA  ALA {chain}   1       0.000   0.000   0.000  1.00  0.00           C\n"
        "END\n"
    ).encode()


def _pdb_multi(*chains: str) -> bytes:
    lines = []
    serial = 1
    for chain in chains:
        lines.append(
            f"ATOM  {serial:5d}  CA  ALA {chain}   1       0.000   0.000   0.000  1.00  0.00           C\n"
        )
        serial += 1
    lines.append("END\n")
    return "".join(lines).encode()


def _cif(chain: str) -> bytes:
    return (
        "data_test\n"
        "#\n"
        "loop_\n"
        "_atom_site.group_PDB\n"
        "_atom_site.id\n"
        "_atom_site.type_symbol\n"
        "_atom_site.label_atom_id\n"
        "_atom_site.label_comp_id\n"
        "_atom_site.label_asym_id\n"
        "_atom_site.auth_atom_id\n"
        "_atom_site.auth_comp_id\n"
        "_atom_site.auth_asym_id\n"
        "_atom_site.pdbx_PDB_model_num\n"
        f"ATOM 1 C CA ALA {chain} CA ALA {chain} 1\n"
        "#\n"
    ).encode()


def _payload(version, inputs, parameters=None):
    step = {
        "id": "align",
        "tool_version_id": str(tool_version("via-align", version).id),
        "inputs": inputs,
    }
    if parameters is not None:
        step["parameters"] = parameters
    return {"goal": "Compare protein structures", "steps": [step]}


def test_via_align_pairwise_plan_outputs_and_command(workspace, user):
    query, target = _structures(workspace)
    payload = _payload(
        "0.3.1-align",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
        {
            "query_chain": "A",
            "input_kind": "predicted",
            "threads": 2,
        },
    )
    built = build_plan(workspace, user, payload)
    step = built["steps"][0]
    assert step["outputs"] == {
        "alignment_tsv": ["results/via_align/query_vs_target.tsv"]
    }
    assert step["network"] is False

    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "via-align",
        "/workspace/results/via_align/staging/pair/query.cif:A",
        "/workspace/results/via_align/staging/pair/target.pdb",
        "--alignment",
        "--residues",
        "--input-kind",
        "predicted",
        "--threads",
        "2",
        "-o",
        "/workspace/results/via_align/query_vs_target.tsv",
    ]

    adapters.prepare(
        step["adapter"],
        adapters.AdapterContext(
            workspace=workspace,
            parameters=step["parameters"],
            inputs=step["input_paths"],
            outputs=step["outputs"],
        ),
    )
    stage = workspace_root(workspace) / "results/via_align/staging/pair"
    assert (stage / "query.cif").read_bytes() == b"data_query\n"
    assert (stage / "target.pdb").read_bytes() == b"ATOM query target\n"


def test_via_align_superpose_outputs_and_command(workspace, user):
    query, target = _structures(workspace)
    payload = _payload(
        "0.3.1-superpose",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
        {"target_chain": "B"},
    )
    step = build_plan(workspace, user, payload)["steps"][0]
    assert step["outputs"] == {
        "alignment_tsv": ["results/via_align/query_vs_target.tsv"],
        "superposed_pdb": [
            "results/via_align/superposed/query_vs_target/query+target_B.pdb"
        ],
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "via-align",
        "/workspace/results/via_align/staging/pair/query.cif",
        "/workspace/results/via_align/staging/pair/target.pdb:B",
        "--alignment",
        "--residues",
        "--threads",
        "1",
        "--superpose",
        "/workspace/results/via_align/superposed/query_vs_target",
        "--matrix",
        "-o",
        "/workspace/results/via_align/query_vs_target.tsv",
    ]


def test_via_align_superpose_includes_structure_chain_labels(workspace, user):
    query = make_file(workspace, "data/1ash.cif", _cif("A"))
    target = make_file(workspace, "data/1mbo.pdb.gz", gzip.compress(_pdb("B")))
    payload = _payload(
        "0.3.1-superpose",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
    )
    step = build_plan(workspace, user, payload)["steps"][0]
    assert step["outputs"]["superposed_pdb"] == [
        "results/via_align/superposed/1ash_vs_1mbo/1ash_A+1mbo_B.pdb"
    ]


def test_via_align_superpose_requires_chain_for_multichain_input(workspace, user):
    query = make_file(workspace, "data/query.pdb", _pdb_multi("A", "B"))
    target = make_file(workspace, "data/target.pdb", _pdb("A"))
    payload = _payload(
        "0.3.1-superpose",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    errors = exc.value.errors
    assert "output_contract" in {error["code"] for error in errors}
    assert any("multiple protein chains" in error["message"] for error in errors)

    payload["steps"][0]["parameters"] = {"query_chain": "A"}
    step = build_plan(workspace, user, payload)["steps"][0]
    assert step["outputs"]["superposed_pdb"] == [
        "results/via_align/superposed/query_vs_target/query_A+target_A.pdb"
    ]


def test_via_align_search_stages_targets_and_options(workspace, user):
    query = make_file(workspace, "data/query.cif", b"data_query\n")
    target_1 = make_file(workspace, "data/1mbo.cif", b"data_1mbo\n")
    target_2 = make_file(workspace, "data/1ash.pdb.gz", b"\x1f\x8bdata\n")
    payload = _payload(
        "0.3.1-search",
        {
            "query": {"file_id": str(query.id)},
            "targets": [
                {"file_id": str(target_1.id)},
                {"file_id": str(target_2.id)},
            ],
        },
        {
            "query_chain": "A",
            "min_z": "off",
            "max_hits": 5,
            "sort": "z",
            "adjust": "off",
            "threads": 4,
        },
    )
    step = build_plan(workspace, user, payload)["steps"][0]
    assert step["outputs"] == {
        "hits_tsv": ["results/via_align/query_search.tsv"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "via-align",
        "/workspace/results/via_align/staging/search/query.cif:A",
        "/workspace/results/via_align/staging/search_targets",
        "--alignment",
        "--residues",
        "--no-cache",
        "--min-z",
        "off",
        "--max-hits",
        "5",
        "--sort",
        "z",
        "--adjust",
        "off",
        "--threads",
        "4",
        "-o",
        "/workspace/results/via_align/query_search.tsv",
    ]

    adapters.prepare(
        step["adapter"],
        adapters.AdapterContext(
            workspace=workspace,
            parameters=step["parameters"],
            inputs=step["input_paths"],
            outputs=step["outputs"],
        ),
    )
    root = workspace_root(workspace) / "results/via_align/staging"
    assert (root / "search/query.cif").is_file()
    assert (root / "search_targets/1mbo.cif").read_bytes() == b"data_1mbo\n"
    assert (root / "search_targets/1ash.pdb.gz").is_file()


def test_via_align_all_vs_all_stages_structures(workspace, user):
    first = make_file(workspace, "data/a.cif", b"a\n")
    second = make_file(workspace, "data/b.pdb", b"b\n")
    payload = _payload(
        "0.3.1-all-vs-all",
        {
            "structures": [
                {"file_id": str(first.id)},
                {"file_id": str(second.id)},
            ]
        },
        {"min_z": "6", "threads": 2},
    )
    step = build_plan(workspace, user, payload)["steps"][0]
    assert step["outputs"] == {
        "hits_tsv": ["results/via_align/all_vs_all.tsv"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv == [
        "via-align",
        "/workspace/results/via_align/staging/all_vs_all",
        "--alignment",
        "--residues",
        "--no-cache",
        "--min-z",
        "6",
        "--sort",
        "both",
        "--adjust",
        "on",
        "--threads",
        "2",
        "-o",
        "/workspace/results/via_align/all_vs_all.tsv",
    ]
    adapters.prepare(
        step["adapter"],
        adapters.AdapterContext(
            workspace=workspace,
            parameters=step["parameters"],
            inputs=step["input_paths"],
            outputs=step["outputs"],
        ),
    )
    stage = workspace_root(workspace) / "results/via_align/staging/all_vs_all"
    assert (stage / "a.cif").is_file()
    assert (stage / "b.pdb").is_file()


def test_via_align_search_exhaustive_conflicts(workspace, user):
    query, target = _structures(workspace)
    base_inputs = {
        "query": {"file_id": str(query.id)},
        "targets": {"file_id": str(target.id)},
    }
    payload = _payload(
        "0.3.1-search",
        base_inputs,
        {"exhaustive": True, "min_score": 0},
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert any(
        "exhaustive cannot be combined with min_score" in error["message"]
        for error in exc.value.errors
    )

    payload = _payload(
        "0.3.1-search",
        base_inputs,
        {"exhaustive": True, "sort": "z"},
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert any(
        "leave sort at 'both'" in error["message"]
        for error in exc.value.errors
    )


def test_via_align_rejects_non_structure_input(workspace, user):
    query = make_file(workspace, "data/query.cif", b"data_query\n")
    target = make_file(workspace, "data/notes.txt", b"not a structure\n")
    payload = _payload(
        "0.3.1-align",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert "output_contract" in {error["code"] for error in exc.value.errors}
    assert any(
        "must be PDB or mmCIF" in error["message"]
        for error in exc.value.errors
    )


def test_via_align_invalid_chain_and_threshold_rejected(workspace, user):
    query, target = _structures(workspace)
    payload = _payload(
        "0.3.1-align",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
        {"query_chain": "../A"},
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    payload = _payload(
        "0.3.1-search",
        {
            "query": {"file_id": str(query.id)},
            "targets": {"file_id": str(target.id)},
        },
        {"min_z": "low"},
    )
    with pytest.raises(PlanValidationError) as exc:
        build_plan(workspace, user, payload)
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_via_align_superpose_runtime_registers_artifacts(workspace, user):
    query, target = _structures(workspace)
    payload = _payload(
        "0.3.1-superpose",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
    )
    run = approve_plan(create_plan(workspace, user, payload), user)
    step = claim_step()
    client = FakePodmanClient(
        digest=step.tool_version.image_digest,
        files=files_for_step(step),
    )
    process_step(step.id, client)

    step.refresh_from_db()
    assert step.status == RunStep.Status.COMPLETED, (step.error, step.validation)
    assert client.runs[0]["mount_point"] == "/workspace"
    assert client.runs[0]["argv"][0] == "via-align"
    assert run.artifacts.count() == 2
    assert sorted(
        run.artifacts.values_list("path", flat=True)
    ) == [
        "results/via_align/query_vs_target.tsv",
        "results/via_align/superposed/query_vs_target/query+target.pdb",
    ]
    from apps.runs.references import references_for_steps

    references = references_for_steps(run.steps.all())
    assert references[0]["name"] == "DNALinux Tonina"
    assert references[1]["name"] == "via-align"
    assert "Scaling agentic discovery reveals anomalous biological phenomena" in references[1]["citation"]
    assert "10.64898/2026.12.17.774882" in references[1]["citation"]
    assert references[-1]["name"] == "OmicsContainers"


def test_via_align_validation_allows_empty_search_with_header(workspace):
    header = (
        b"query\ttarget\tscore\tz\taligned\trmsd\tidentity\tquery_length\t"
        b"target_length\tquery_start\tquery_end\ttarget_start\ttarget_end\t"
        b"blocks\tresidues\tquery_alignment\ttarget_alignment\tscore_plus_z\tcover\n"
    )
    make_file(workspace, "results/via_align/hits.tsv", header)
    checks = adapters.validate_outputs(
        "via_align_search",
        workspace,
        {"hits_tsv": ["results/via_align/hits.tsv"]},
    )
    assert adapters.validation_ok(checks)

    checks = adapters.validate_outputs(
        "via_align",
        workspace,
        {"alignment_tsv": ["results/via_align/hits.tsv"]},
    )
    assert not adapters.validation_ok(checks)
