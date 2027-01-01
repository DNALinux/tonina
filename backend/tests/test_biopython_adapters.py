import ast
from types import SimpleNamespace

import pytest

from apps.runs import adapters
from apps.runs.models import RunStep
from apps.runs.plan_builder import PlanValidationError, approve_plan, build_plan, create_plan
from apps.runtime_service.services import claim_step, process_step
from services.paths import workspace_root

from .helpers import FakePodmanClient, files_for_step, make_file, tool_version

pytestmark = pytest.mark.django_db


def _build(workspace, user, version, inputs=None, parameters=None):
    step = {
        "id": "s1",
        "tool_version_id": str(tool_version("biopython", version).id),
        "inputs": inputs or {},
    }
    if parameters is not None:
        step["parameters"] = parameters
    return build_plan(workspace, user, {"goal": "Biopython operation", "steps": [step]})


def _f(workspace, name="data/sequences.fasta", content=b">s1\nACGTACGT\n"):
    return make_file(workspace, name, content)


def test_biopython_catalog_exposes_all_operations():
    versions = {
        version.version: version
        for version in tool_version("biopython", "1.89").tool.versions.all()
    }
    expected = {
        "1.89": ("biopython_stats", False),
        "1.89-convert": ("biopython_convert", False),
        "1.89-seq-utils": ("biopython_seq_utils", False),
        "1.89-translate": ("biopython_translate", False),
        "1.89-align": ("biopython_align", False),
        "1.89-tree": ("biopython_tree", False),
        "1.89-tree-report": ("biopython_tree_report", False),
        "1.89-protein-properties": ("biopython_protein_properties", False),
        "1.89-tree-compare": ("biopython_tree_compare", False),
        "1.89-consensus-tree": ("biopython_consensus_tree", False),
        "1.89-codon-usage": ("biopython_codon_usage", False),
        "1.89-contacts": ("biopython_contacts", False),
        "1.89-pdb": ("biopython_pdb", False),
        "1.89-restriction": ("biopython_restriction", False),
        "1.89-motifs": ("biopython_motifs", False),
        "1.89-entrez-search": ("biopython_entrez_search", True),
        "1.89-entrez-fetch": ("biopython_entrez_fetch", True),
        "1.89-blast": ("biopython_blast", True),
    }
    for version, (adapter, network) in expected.items():
        assert version in versions
        assert versions[version].adapter == adapter
        assert versions[version].network is network
        assert versions[version].support_status == "available"
    tool = versions["1.89"].tool
    assert "not yet integrated" not in tool.description.lower()


def test_convert_plan_and_command(workspace, user):
    source = _f(workspace, "data/input.gb", b"LOCUS       X 4 bp DNA\n")
    built = _build(
        workspace,
        user,
        "1.89-convert",
        {"input": {"file_id": str(source.id)}},
        {"output_format": "fasta"},
    )
    step = built["steps"][0]
    assert step["outputs"] == {"converted": ["results/biopython/input.fasta"]}
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[3:] == [
        "convert",
        "/workspace/data/input.gb",
        "/workspace/results/biopython/input.fasta",
        "auto",
        "fasta",
    ]


def test_seq_utils_plan_and_command(workspace, user):
    source = _f(workspace, "data/sequences.fasta.gz", b"\x1f\x8b")
    step = _build(
        workspace,
        user,
        "1.89-seq-utils",
        {"sequences": [{"file_id": str(source.id)}]},
    )["steps"][0]
    assert step["outputs"] == {
        "metrics": ["results/biopython/sequence_metrics.json"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[3:] == [
        "seq_utils",
        "/workspace/results/biopython/sequence_metrics.json",
        "/workspace/data/sequences.fasta.gz",
    ]


def test_translate_plan_and_options(workspace, user):
    source = _f(workspace)
    step = _build(
        workspace,
        user,
        "1.89-translate",
        {"sequences": [{"file_id": str(source.id)}]},
        {"table": 2},
    )["steps"][0]
    assert step["outputs"] == {"proteins": ["results/biopython/translated.fasta"]}
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[3:] == [
        "translate",
        "2",
        "0",
        "0",
        "/workspace/results/biopython/translated.fasta",
        "/workspace/data/sequences.fasta",
    ]
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-translate",
            {"sequences": [{"file_id": str(source.id)}]},
            {"cds": True, "to_stop": True},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}


def test_align_plan_and_command(workspace, user):
    query = _f(workspace, "data/q.fasta", b">q\nACCGGT\n")
    target = _f(workspace, "data/t.fasta", b">t\nACGGT\n")
    step = _build(
        workspace,
        user,
        "1.89-align",
        {
            "query": {"file_id": str(query.id)},
            "target": {"file_id": str(target.id)},
        },
        {"mode": "local", "match_score": 2},
    )["steps"][0]
    assert step["outputs"] == {
        "alignment": ["results/biopython/q_vs_t_alignment.json"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[3:] == [
        "align",
        "local",
        "2",
        "0.0",
        "-1.0",
        "/workspace/data/q.fasta",
        "/workspace/data/t.fasta",
        "/workspace/results/biopython/q_vs_t_alignment.json",
    ]


def test_tree_and_tree_report_chain(workspace, user):
    alignment = _f(workspace, "data/alignment.fasta", b">a\nACGT\n>b\nACGA\n>c\nACCT\n")
    tree_step = {
        "id": "tree",
        "tool_version_id": str(tool_version("biopython", "1.89-tree").id),
        "parameters": {"method": "upgma", "model": "blastn"},
        "inputs": {"alignment": {"file_id": str(alignment.id)}},
    }
    report_step = {
        "id": "report",
        "tool_version_id": str(tool_version("biopython", "1.89-tree-report").id),
        "parameters": {"taxon_a": "a", "taxon_b": "b"},
        "inputs": {"tree": {"from_step": "tree", "output": "tree_newick"}},
    }
    built = build_plan(workspace, user, {"goal": "Tree", "steps": [tree_step, report_step]})
    assert built["steps"][0]["outputs"] == {
        "tree_newick": ["results/biopython/alignment.nwk"],
        "tree_ascii": ["results/biopython/alignment_tree.txt"],
    }
    assert built["steps"][1]["outputs"] == {
        "report": ["results/biopython/alignment_tree_report.json"]
    }
    tree_command = adapters.build_command(
        "biopython_tree",
        built["steps"][0]["parameters"],
        built["steps"][0]["input_paths"],
        built["steps"][0]["outputs"],
    )
    assert tree_command.argv[3:7] == ["tree", "fasta", "upgma", "blastn"]
    report_command = adapters.build_command(
        "biopython_tree_report",
        built["steps"][1]["parameters"],
        built["steps"][1]["input_paths"],
        built["steps"][1]["outputs"],
    )
    assert report_command.argv[3:] == [
        "tree_report",
        "newick",
        "a",
        "b",
        "/workspace/results/biopython/alignment.nwk",
        "/workspace/results/biopython/alignment_tree_report.json",
    ]

    with pytest.raises(PlanValidationError) as exc:
        build_plan(
            workspace,
            user,
            {
                "goal": "Bad report",
                "steps": [
                    {
                        "id": "report",
                        "tool_version_id": str(
                            tool_version("biopython", "1.89-tree-report").id
                        ),
                        "parameters": {"taxon_a": "a"},
                        "inputs": {"tree": {"file_id": str(alignment.id)}},
                    }
                ],
            },
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}


def test_protein_properties_plan_and_command(workspace, user):
    first = _f(workspace, "data/one.faa", b">p1\nMKWVTF\n")
    second = _f(workspace, "data/two.fasta.gz", b"gzip")
    step = _build(
        workspace,
        user,
        "1.89-protein-properties",
        {"sequences": [{"file_id": str(first.id)}, {"file_id": str(second.id)}]},
    )["steps"][0]
    assert step["outputs"] == {
        "properties": ["results/biopython/protein_properties.json"]
    }
    command = adapters.build_command(
        "biopython_protein_properties",
        step["parameters"],
        step["input_paths"],
        step["outputs"],
    )
    assert command.argv[3:] == [
        "protein_properties",
        "/workspace/results/biopython/protein_properties.json",
        "/workspace/data/one.faa",
        "/workspace/data/two.fasta.gz",
    ]


def test_tree_compare_plan_and_command(workspace, user):
    tree_a = _f(workspace, "data/nj.nwk", b"((a,b),(c,d));\n")
    tree_b = _f(workspace, "data/upgma.xml", b"<phyloxml/>\n")
    inputs = {
        "tree_a": {"file_id": str(tree_a.id)},
        "tree_b": {"file_id": str(tree_b.id)},
    }
    for parameters, flag in (({}, "0"), ({"rooted": True}, "1")):
        step = _build(workspace, user, "1.89-tree-compare", inputs, parameters)[
            "steps"
        ][0]
        assert step["outputs"] == {
            "comparison": ["results/biopython/nj_vs_upgma_tree_comparison.json"]
        }
        command = adapters.build_command(
            "biopython_tree_compare",
            step["parameters"],
            step["input_paths"],
            step["outputs"],
        )
        assert command.argv[3:] == [
            "tree_compare",
            flag,
            "/workspace/data/nj.nwk",
            "/workspace/data/upgma.xml",
            "/workspace/results/biopython/nj_vs_upgma_tree_comparison.json",
        ]

    notes = _f(workspace, "data/notes.txt", b"not a tree\n")
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-tree-compare",
            {**inputs, "tree_b": {"file_id": str(notes.id)}},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}


@pytest.mark.parametrize("extension", ["nwk", "tre", "TRE.gz", "dnd", "treefile"])
def test_tree_tools_accept_common_tree_extensions(workspace, user, extension):
    tree = {"file_id": str(_f(workspace, f"data/nj.{extension}", b"(a,b,(c,d));\n").id)}
    report = _build(workspace, user, "1.89-tree-report", {"tree": tree})["steps"][0]
    assert report["outputs"] == {"report": ["results/biopython/nj_tree_report.json"]}
    compare = _build(
        workspace, user, "1.89-tree-compare", {"tree_a": tree, "tree_b": tree}
    )["steps"][0]
    assert compare["outputs"] == {
        "comparison": ["results/biopython/nj_vs_nj_tree_comparison.json"]
    }


def test_consensus_tree_plan_and_command(workspace, user):
    first = {"file_id": str(_f(workspace, "data/boot.tre", b"((a,b),(c,d));\n").id)}
    second = {"file_id": str(_f(workspace, "data/more.nwk", b"((a,b),(c,d));\n").id)}
    step = _build(workspace, user, "1.89-consensus-tree", {"trees": [first]})["steps"][0]
    assert step["outputs"] == {
        "tree_newick": ["results/biopython/boot_consensus.nwk"],
        "tree_ascii": ["results/biopython/boot_consensus.txt"],
        "report": ["results/biopython/boot_consensus.json"],
    }
    step = _build(
        workspace,
        user,
        "1.89-consensus-tree",
        {"trees": [first, second]},
        {"min_support_percent": 70, "rooted": True},
    )["steps"][0]
    command = adapters.build_command(
        "biopython_consensus_tree",
        step["parameters"],
        step["input_paths"],
        step["outputs"],
    )
    assert command.argv[3:] == [
        "consensus_tree",
        "1",
        "70",
        "/workspace/results/biopython/boot_and_1_more_consensus.nwk",
        "/workspace/results/biopython/boot_and_1_more_consensus.txt",
        "/workspace/results/biopython/boot_and_1_more_consensus.json",
        "/workspace/data/boot.tre",
        "/workspace/data/more.nwk",
    ]
    # Groups in less than half of the trees could contradict each other.
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-consensus-tree",
            {"trees": [first]},
            {"min_support_percent": 30},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_codon_usage_plan_and_command(workspace, user):
    genes = _f(workspace, "data/genes.ffn", b">g\nATGTAA\n")
    step = _build(
        workspace,
        user,
        "1.89-codon-usage",
        {"sequences": [{"file_id": str(genes.id)}]},
        {"table": 11},
    )["steps"][0]
    command = adapters.build_command(
        "biopython_codon_usage",
        step["parameters"],
        step["input_paths"],
        step["outputs"],
    )
    assert command.argv[3:] == [
        "codon_usage",
        "11",
        "/workspace/results/biopython/codon_usage.json",
        "/workspace/data/genes.ffn",
    ]


def test_contacts_plan_and_command(workspace, user):
    pdb = {"structure": {"file_id": str(_f(workspace, "data/4hhb.pdb", b"ATOM\n").id)}}
    cases = [
        ({}, ["", "", "", "5"], "4hhb_ligand_contacts.json"),
        ({"ligand": "HEM", "distance": 4}, ["HEM", "", "", "4"], "4hhb_HEM_contacts.json"),
        (
            {"chain_a": "A", "chain_b": "B"},
            ["", "A", "B", "5"],
            "4hhb_A_B_contacts.json",
        ),
    ]
    for parameters, arguments, output in cases:
        step = _build(workspace, user, "1.89-contacts", pdb, parameters)["steps"][0]
        command = adapters.build_command(
            "biopython_contacts",
            step["parameters"],
            step["input_paths"],
            step["outputs"],
        )
        assert command.argv[3:] == [
            "contacts",
            *arguments,
            "/workspace/data/4hhb.pdb",
            f"/workspace/results/biopython/{output}",
        ]
    for parameters in (
        {"chain_a": "A"},
        {"chain_a": "A", "chain_b": "A"},
        {"ligand": "HEM", "chain_a": "A", "chain_b": "B"},
    ):
        with pytest.raises(PlanValidationError) as exc:
            _build(workspace, user, "1.89-contacts", pdb, parameters)
        assert "output_contract" in {error["code"] for error in exc.value.errors}


def _from_container_script(name):
    """One function of the container script, which needs Biopython as a whole."""
    wanted = {name, "_TOO_CLOSE", "_TOO_CLOSE_TO_METAL", "_BOND_RADII"}
    body = [
        node
        for node in ast.parse(adapters.BIOPYTHON_OPERATION_SCRIPT).body
        if getattr(node, "name", None) in wanted
        or (isinstance(node, ast.Assign) and node.targets[0].id in wanted)
    ]
    scope = {}
    exec(compile(ast.Module(body, []), "container script", "exec"), scope)
    return scope[name]


@pytest.mark.parametrize(
    "distance, first, second, expected",
    [
        (2.06, ("N",), ("O",), True),  # lysine and heme in 4HHB
        (2.75, ("N",), ("O",), False),  # hydrogen bond
        (2.03, ("S",), ("S",), False),  # disulfide bond
        (1.33, ("C",), ("N",), False),  # peptide bond
        (0.77, ("C",), ("C",), True),
        (2.14, ("N",), ("FE",), False),  # histidine and heme iron
        (1.61, ("O",), ("CA",), True),  # too close, even for a metal
        (2.06, ("N", "A"), ("O", "B"), False),  # alternative positions
        (2.06, ("N", " ", 0.5), ("O", " ", 0.5), False),  # two halves
        (2.06, ("N", " ", 0.0), ("O", " ", 0.0), True),  # file without occupancy
    ],
)
def test_contacts_warn_about_atoms_that_are_too_close(distance, first, second, expected):
    def atom(element, position=" ", occupancy=1.0):
        return SimpleNamespace(
            element=element, occupancy=occupancy, get_altloc=lambda: position
        )

    is_too_close = _from_container_script("is_too_close")
    assert is_too_close(distance, atom(*first), atom(*second)) is expected


def test_pdb_plan_and_command(workspace, user):
    structure = _f(
        workspace,
        "data/1crn.pdb",
        b"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00  0.00           C\n",
    )
    step = _build(
        workspace,
        user,
        "1.89-pdb",
        {"structure": {"file_id": str(structure.id)}},
        {"chain": "A", "residue_a": 1, "residue_b": 10},
    )["steps"][0]
    assert step["outputs"] == {
        "report": ["results/biopython/1crn_structure.json"]
    }
    command = adapters.build_command(
        step["adapter"], step["parameters"], step["input_paths"], step["outputs"]
    )
    assert command.argv[3:] == [
        "pdb",
        "A",
        "1",
        "10",
        "/workspace/data/1crn.pdb",
        "/workspace/results/biopython/1crn_structure.json",
    ]
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-pdb",
            {"structure": {"file_id": str(structure.id)}},
            {"residue_a": 1},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}


def test_restriction_and_motifs_plans(workspace, user):
    source = _f(workspace)
    restriction = _build(
        workspace,
        user,
        "1.89-restriction",
        {"sequences": [{"file_id": str(source.id)}]},
        {"enzymes": "EcoRI,BamHI"},
    )["steps"][0]
    assert restriction["outputs"] == {
        "sites": ["results/biopython/restriction_sites.json"]
    }
    command = adapters.build_command(
        restriction["adapter"],
        restriction["parameters"],
        restriction["input_paths"],
        restriction["outputs"],
    )
    assert command.argv[3:] == [
        "restriction",
        "EcoRI,BamHI",
        "/workspace/results/biopython/restriction_sites.json",
        "/workspace/data/sequences.fasta",
    ]

    motifs = _build(
        workspace,
        user,
        "1.89-motifs",
        {"sequences": [{"file_id": str(source.id)}]},
    )["steps"][0]
    assert motifs["outputs"] == {"motifs": ["results/biopython/motifs.json"]}
    command = adapters.build_command(
        motifs["adapter"],
        motifs["parameters"],
        motifs["input_paths"],
        motifs["outputs"],
    )
    assert command.argv[3:] == [
        "motifs",
        "/workspace/results/biopython/motifs.json",
        "/workspace/data/sequences.fasta",
    ]


def test_entrez_and_blast_plans(workspace, user):
    search = _build(
        workspace,
        user,
        "1.89-entrez-search",
        {},
        {"email": "researcher@example.org", "term": "biopython", "retmax": 5},
    )["steps"][0]
    assert search["outputs"] == {
        "results": ["results/biopython/entrez_search.json"]
    }
    assert search["network"] is True
    command = adapters.build_command(
        search["adapter"], search["parameters"], search["input_paths"], search["outputs"]
    )
    assert command.argv[3:] == [
        "entrez_search",
        "researcher@example.org",
        "pubmed",
        "biopython",
        "5",
        "/workspace/results/biopython/entrez_search.json",
    ]

    fetch = _build(
        workspace,
        user,
        "1.89-entrez-fetch",
        {},
        {
            "email": "researcher@example.org",
            "accession": "EU490707",
            "output_format": "fasta",
        },
    )["steps"][0]
    assert fetch["outputs"] == {
        "record": ["results/biopython/EU490707.fasta"]
    }
    assert fetch["network"] is True
    command = adapters.build_command(
        fetch["adapter"], fetch["parameters"], fetch["input_paths"], fetch["outputs"]
    )
    assert command.argv[3:] == [
        "entrez_fetch",
        "researcher@example.org",
        "nucleotide",
        "EU490707",
        "fasta",
        "/workspace/results/biopython/EU490707.fasta",
    ]

    query = _f(workspace, "data/query.fasta", b">q\nACGT\n")
    blast = _build(
        workspace,
        user,
        "1.89-blast",
        {"query": {"file_id": str(query.id)}},
        {
            "email": "researcher@example.org",
            "program": "blastn",
            "database": "nt",
            "fetch_hits": True,
        },
    )["steps"][0]
    assert blast["outputs"] == {
        "hits": ["results/biopython/query_blast.json"]
    }
    assert blast["network"] is True
    command = adapters.build_command(
        blast["adapter"], blast["parameters"], blast["input_paths"], blast["outputs"]
    )
    assert command.argv[3:] == [
        "blast",
        "researcher@example.org",
        "blastn",
        "nt",
        "5",
        "1",
        "/workspace/data/query.fasta",
        "/workspace/results/biopython/query_blast.json",
    ]


def test_invalid_biopython_inputs_and_parameters(workspace, user):
    notes = _f(workspace, "data/notes.txt", b"not a sequence\n")
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-seq-utils",
            {"sequences": [{"file_id": str(notes.id)}]},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    _f(workspace, "data/alignment.fasta", b">a\nACGT\n>b\nACGT\n")
    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-tree",
            {"alignment": {"file_id": str(notes.id)}},
        )
    assert "output_contract" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-entrez-search",
            {},
            {"email": "not-an-email", "term": "biopython"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}

    with pytest.raises(PlanValidationError) as exc:
        _build(
            workspace,
            user,
            "1.89-restriction",
            {"sequences": [{"file_id": str(notes.id)}]},
            {"enzymes": "EcoRI;rm"},
        )
    assert "invalid_parameter" in {error["code"] for error in exc.value.errors}


def test_biopython_runtime_validates_and_registers(workspace, user):
    source = _f(workspace, "data/input.gb", b"LOCUS       X 4 bp DNA\n")
    payload = {
        "goal": "Convert",
        "steps": [
            {
                "id": "convert",
                "tool_version_id": str(tool_version("biopython", "1.89-convert").id),
                "parameters": {"output_format": "fasta"},
                "inputs": {"input": {"file_id": str(source.id)}},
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
    assert run.artifacts.get().path == "results/biopython/input.fasta"
    assert client.runs[0]["mount_point"] == "/workspace"


def test_all_biopython_validators_accept_expected_outputs(workspace):
    cases = [
        ("biopython_stats", {"statistics": ["results/biopython/sequence_stats.json"]}),
        ("biopython_convert", {"converted": ["results/biopython/input.fasta"]}),
        ("biopython_seq_utils", {"metrics": ["results/biopython/sequence_metrics.json"]}),
        ("biopython_translate", {"proteins": ["results/biopython/translated.fasta"]}),
        ("biopython_align", {"alignment": ["results/biopython/q_vs_t_alignment.json"]}),
        (
            "biopython_tree",
            {
                "tree_newick": ["results/biopython/alignment.nwk"],
                "tree_ascii": ["results/biopython/alignment_tree.txt"],
            },
        ),
        ("biopython_tree_report", {"report": ["results/biopython/tree_report.json"]}),
        (
            "biopython_protein_properties",
            {"properties": ["results/biopython/protein_properties.json"]},
        ),
        (
            "biopython_tree_compare",
            {"comparison": ["results/biopython/a_vs_b_tree_comparison.json"]},
        ),
        (
            "biopython_consensus_tree",
            {
                "tree_newick": ["results/biopython/t_consensus.nwk"],
                "tree_ascii": ["results/biopython/t_consensus.txt"],
                "report": ["results/biopython/t_consensus.json"],
            },
        ),
        ("biopython_codon_usage", {"usage": ["results/biopython/codon_usage.json"]}),
        ("biopython_contacts", {"contacts": ["results/biopython/x_A_B_contacts.json"]}),
        ("biopython_pdb", {"report": ["results/biopython/1crn_structure.json"]}),
        ("biopython_restriction", {"sites": ["results/biopython/restriction_sites.json"]}),
        ("biopython_motifs", {"motifs": ["results/biopython/motifs.json"]}),
        ("biopython_entrez_search", {"results": ["results/biopython/entrez_search.json"]}),
        ("biopython_entrez_fetch", {"record": ["results/biopython/EU490707.gb"]}),
        ("biopython_entrez_fetch", {"record": ["results/biopython/EU490707.fasta"]}),
        ("biopython_blast", {"hits": ["results/biopython/query_blast.json"]}),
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


def test_biopython_validation_rejects_wrong_format(workspace):
    make_file(workspace, "results/biopython/bad.fasta", b"not fasta data\n")
    checks = adapters.validate_outputs(
        "biopython_convert",
        workspace,
        {"converted": ["results/biopython/bad.fasta"]},
    )
    assert not adapters.validation_ok(checks)

    make_file(workspace, "results/biopython/bad.nwk", b"not a tree\n")
    checks = adapters.validate_outputs(
        "biopython_tree",
        workspace,
        {
            "tree_newick": ["results/biopython/bad.nwk"],
            "tree_ascii": ["results/biopython/bad.nwk"],
        },
    )
    assert not adapters.validation_ok(checks)

    empty = {
        "biopython_protein_properties": b'{"files": [], "calculated_count": 0}',
        "biopython_tree_compare": b'{"shared_taxa": []}',
        "biopython_consensus_tree": b'{"tree_count": 1, "taxa": ["a"]}',
        "biopython_codon_usage": b'{"codon_count": 0, "codons": []}',
        "biopython_contacts": b'{"kind": "ligands", "ligands": []}',
    }
    for adapter, content in empty.items():
        path = f"results/biopython/{adapter}.json"
        make_file(workspace, path, content)
        checks = adapters.validate_outputs(adapter, workspace, {"report": [path]})
        assert not adapters.validation_ok(checks), adapter
