"""Catalogs: definitions, per-user selection, sharing, chat, and images."""
import json
import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model

from apps.agent.mcp_server import HANDLERS, ToolError
from apps.agent.skills import skill_catalog
from apps.catalogs import images, services
from apps.catalogs.models import Catalog
from apps.chat.services import system_prompt_for
from apps.runs.plan_builder import PlanValidationError, create_plan
from apps.tool_catalog.models import ToolVersion
from apps.tool_catalog.services import current_versions
from services.podman import LocalImage, PodmanClient

from .helpers import make_file, tool_version

URL = "/api/v1/catalogs/"
SINGLE_CELL_TOOLS = ["biopython", "geo", "seurat", "single-cell-rna-qc", "sra-toolkit"]


def _own(user, name="Mine", skills=("fastqc",), tools=("fastqc",)) -> Catalog:
    return Catalog.objects.create(
        owner=user, name=name, skills=list(skills), tools=list(tools)
    )


# --- definitions ------------------------------------------------------------


def test_every_skill_and_tool_is_in_a_catalog_and_every_name_exists(user):
    catalogs = [services.core_catalog(), *services.catalogs_for(user)]
    listed_skills = {name for catalog in catalogs for name in catalog.skills}
    listed_tools = {slug for catalog in catalogs for slug in catalog.tools}
    assert listed_skills == {item["name"] for item in skill_catalog()}
    assert listed_tools == {version.tool.slug for version in current_versions()}


def test_skill_descriptions_are_the_skills_own():
    """Nested fields (environment variables) also have a description."""
    skills = {item["name"]: item for item in skill_catalog()}
    assert skills["drug_clinical"]["description"].startswith("Query drug")
    assert skills["variant_databases"]["description"].startswith("Query human variant")
    assert all(item["description"] and item["tags"] for item in skills.values())


def test_items_link_skills_to_their_tools(auth_client):
    data = auth_client.get(f"{URL}items/").data
    related = {item["name"]: item["tools"] for item in data["skills"]}
    assert related["seurat-load-qc"] == ["seurat"]
    assert related["single-cell-rna-qc"] == ["single-cell-rna-qc"]
    assert related["bwa-mem"] == ["bwa"]
    assert related["literature_search"] == []


# --- selection --------------------------------------------------------------


def test_only_single_cell_is_on_until_the_user_chooses(api_client, db):
    user = get_user_model().objects.create_user(username="new", password="pw-new-123")
    api_client.force_authenticate(user=user)
    data = api_client.get(URL).data
    assert data["everything"] is False
    assert data["selected"] == ["single-cell"]
    assert data["allowed_tools"] == SINGLE_CELL_TOOLS
    allowed = services.allowed_for(user)
    assert {"biopython", "seurat-cluster", "literature_search"} <= allowed.skills
    assert "fastqc" not in allowed.skills

    # Everything is a choice like any other, and it is kept.
    data = api_client.put(f"{URL}selection/", {"everything": True}, format="json").data
    assert (data["everything"], data["selected"]) == (True, [])
    assert api_client.get(URL).data["everything"] is True
    assert services.allowed_for(user) == services.Allowed()


def test_starter_catalogs_are_listed_in_order(auth_client):
    data = auth_client.get(URL).data
    assert [catalog["key"] for catalog in data["catalogs"]] == [
        "single-cell",
        "dna-sequencing",
        "protein",
    ]


def test_selected_catalogs_combine_and_include_core(auth_client, user, other_user):
    mine = _own(user, skills=["gatk"], tools=[])
    response = auth_client.put(
        f"{URL}selection/",
        {"everything": False, "selected": ["single-cell", str(mine.pk)]},
        format="json",
    )
    assert response.status_code == 200
    assert response.data["allowed_tools"] == SINGLE_CELL_TOOLS
    allowed = services.allowed_for(user)
    assert {"seurat-cluster", "gatk", "literature_search"} <= allowed.skills
    assert "protein_figure" not in allowed.skills
    assert services.allowed_for(other_user).skills is None

    auth_client.put(f"{URL}selection/", {"everything": True}, format="json")
    assert services.allowed_for(user).skills is None


def test_only_core_is_left_with_no_catalog_on(auth_client, conversation, user):
    response = auth_client.put(
        f"{URL}selection/", {"everything": False, "selected": []}, format="json"
    )
    assert response.status_code == 200
    data = auth_client.get(URL).data
    assert (data["everything"], data["selected"], data["allowed_tools"]) == (False, [], [])
    assert services.allowed_for(user).skills == set(services.core_catalog().skills)

    prompt = system_prompt_for(conversation, "Run fastqc on my reads")
    assert "- literature_search:" in prompt
    assert "- seurat-cluster:" not in prompt
    assert '"DNA sequencing" catalog, which is off' in prompt


def test_selection_rejects_unknown_and_foreign_catalogs(
    auth_client, other_user
):
    foreign = _own(other_user)
    for selected in (["nope"], ["*"], [str(foreign.pk)]):
        response = auth_client.put(
            f"{URL}selection/",
            {"everything": False, "selected": selected},
            format="json",
        )
        assert response.status_code == 400


# --- own catalogs -----------------------------------------------------------


def test_create_edit_and_delete_own_catalog(auth_client, other_client, user):
    body = {"name": "QC", "skills": ["fastqc"], "tools": ["fastqc"]}
    key = auth_client.post(URL, body, format="json").data["key"]
    assert other_client.put(f"{URL}{key}/", body, format="json").status_code == 404
    assert other_client.delete(f"{URL}{key}/").status_code == 404

    body.update(name="QC and trim", skills=["fastqc", "fastp"])
    assert auth_client.put(f"{URL}{key}/", body, format="json").status_code == 200
    assert Catalog.objects.get().skills == ["fastqc", "fastp"]

    services.select(user, [key, "protein"])
    assert auth_client.delete(f"{URL}{key}/").status_code == 204
    assert services.selected_keys(user) == ["protein"]

    only = _own(user)
    services.select(user, [str(only.pk)])
    assert auth_client.delete(f"{URL}{only.pk}/").status_code == 204
    assert services.selected_keys(user) == []


@pytest.mark.parametrize(
    "body",
    [
        {"name": "Protein", "skills": ["fastqc"]},  # starter name
        {"name": "Empty", "skills": [], "tools": []},
        {"name": "Unknown", "skills": ["no-such-skill"]},
        {"name": "", "skills": ["fastqc"]},
    ],
)
def test_create_rejects_bad_catalogs(auth_client, body):
    response = auth_client.post(URL, body, format="json")
    assert response.status_code == 400
    assert response.data["error"]["message"]


# --- sharing ----------------------------------------------------------------


def test_export_and_import_between_users(auth_client, other_client, other_user):
    response = auth_client.get(f"{URL}single-cell/export/")
    assert 'filename="single-cell.tonina-catalog.json"' in response["Content-Disposition"]
    exported = json.loads(response.content)
    exported["skills"].append("skill-from-another-server")

    imported = other_client.post(f"{URL}import/", exported, format="json")
    assert imported.status_code == 201
    assert imported.data["name"] == "Single cell (2)"
    assert imported.data["missing"] == {
        "skills": ["skill-from-another-server"],
        "tools": [],
    }
    catalog = Catalog.objects.get(owner=other_user)
    assert "seurat-cluster" in catalog.skills
    assert "skill-from-another-server" not in catalog.skills
    assert auth_client.get(f"{URL}{catalog.pk}/export/").status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"name": "x", "skills": ["fastqc"]},
        {"format": "other", "version": 1, "name": "x", "skills": ["fastqc"]},
        {"format": "tonina-catalog", "version": 2, "name": "x", "skills": ["fastqc"]},
        {"format": "tonina-catalog", "version": 1, "name": "x", "skills": "fastqc"},
        {"format": "tonina-catalog", "version": 1, "name": "x", "skills": ["unknown"]},
        {"format": "tonina-catalog", "version": 1, "name": "x", "skills": ["a" * 70000]},
    ],
)
def test_import_rejects_untrusted_files(auth_client, body):
    assert auth_client.post(f"{URL}import/", body, format="json").status_code == 400
    assert not Catalog.objects.exists()


# --- chat, tool server, and plans -------------------------------------------


def _call(name, args, user):
    return HANDLERS[name](args, user)


def test_prompt_only_lists_selected_skills(conversation, user):
    everything = system_prompt_for(conversation, "hello")
    assert "Catalogs that are off" not in everything
    services.select(user, ["single-cell"])
    prompt = system_prompt_for(conversation, "hello")
    assert "- seurat-cluster:" in prompt
    assert "- bwa-mem:" not in prompt
    assert "- Protein: " in prompt
    assert len(prompt) < len(everything)


def test_copies_that_are_off_do_not_make_their_shared_items_look_off(
    conversation, user
):
    single_cell = services.catalogs_for(user)[0]
    for name, extra in (("Copy plus", ["gatk"]), ("Exact copy", [])):
        Catalog.objects.create(
            owner=user,
            name=name,
            description=single_cell.description,
            skills=[*single_cell.skills, *extra],
            tools=list(single_cell.tools),
        )
    services.select(user, ["single-cell"])
    prompt = system_prompt_for(conversation, "Download GSM5821748")
    off = prompt[prompt.index("## Catalogs that are off") :]
    assert "- Copy plus: gatk\n" in f"{off}\n"
    assert "Exact copy" not in off
    assert "seurat" not in off.lower()


def test_request_outside_the_selection_names_the_catalog(conversation, user):
    services.select(user, ["single-cell"])
    prompt = system_prompt_for(conversation, "Run fastqc on my reads")
    assert "match for the skill 'fastqc'" in prompt
    assert '"DNA sequencing" catalog, which is off' in prompt
    assert "Skill: fastqc" not in prompt

    prompt = system_prompt_for(conversation, "Download GSM5821748")
    assert "Skill: geo-gsm-download" in prompt
    assert "looks like a match" not in prompt


def test_tool_server_filters_web_chat_but_not_telegram(workspace, user):
    services.select(user, ["protein"])
    web = {"workspace_id": str(workspace.id)}
    names = {item["name"] for item in _call("list_skills", web, user)["skills"]}
    assert "pydock" in names and "fastqc" not in names
    with pytest.raises(ToolError, match="DNA sequencing"):
        _call("get_skill", {**web, "name": "fastqc"}, user)
    slugs = {item["tool_slug"] for item in _call("list_tools", web, user)["tools"]}
    assert slugs == {"protein-figure", "via-align", "pydock", "biopython"}
    missed = _call("list_tools", {**web, "tool_slug": "seurat"}, user)
    assert "Single cell" in missed["message"]

    # Telegram does not send workspace_id.
    assert len(_call("list_skills", {}, user)["skills"]) == len(skill_catalog())
    assert _call("get_skill", {"name": "fastqc"}, user)["content"]


def test_plans_reject_tools_that_are_off(workspace, user):
    reads = make_file(workspace, "data/r1.fastq")
    payload = {
        "goal": "QC",
        "steps": [
            {
                "id": "qc",
                "tool_version_id": str(tool_version("fastqc", "0.13.0").id),
                "inputs": {"reads": [{"file_id": str(reads.id)}]},
            }
        ],
    }
    services.select(user, ["protein"])
    with pytest.raises(PlanValidationError) as caught:
        create_plan(workspace, user, payload)
    assert caught.value.errors[0]["code"] == "tool_disabled"
    assert "DNA sequencing" in caught.value.errors[0]["message"]

    services.select(user, ["dna-sequencing"])
    plan = create_plan(workspace, user, payload)
    services.select(user, ["protein"])
    plan.refresh_from_db()  # earlier work stays available
    assert plan.steps


# --- images -----------------------------------------------------------------


def _local(names, digests=()) -> LocalImage:
    qualify = PodmanClient.qualify_image_ref
    return LocalImage(
        frozenset(map(qualify, names)), frozenset(map(qualify, digests)), 1000
    )


@pytest.fixture
def podman(monkeypatch, db):
    """Every catalog image on disk, pulled by tag; records removals."""
    on_disk = [
        _local(names=[tag], digests=[ref])
        for tag, ref in sorted(
            {(v.image_ref, v.pinned_ref) for v in ToolVersion.objects.all()}
        )
    ]

    class Podman(PodmanClient):
        images = on_disk
        removed: list[str] = []

        def list_images(self):
            return on_disk

        def remove_image(self, ref):
            self.removed.append(ref)

    Podman.removed = []
    monkeypatch.setattr(images, "PodmanClient", Podman)
    return Podman


def _removable() -> set[str]:
    return {
        re.sub(r".*/|:.*", "", item["label"])
        for item in images.image_report()
        if item["removable"]
    }


def test_images_are_removable_only_when_nobody_needs_them(podman, user, other_user):
    services.select(user, ["single-cell"])
    assert _removable() == set()  # other_user still has everything
    services.select(other_user, ["protein"])
    unused = _removable()
    assert {"bwa", "samtools", "spades", "fastqc", "fastp"} <= unused
    assert not unused & {"scrnaseq_r_workflow", "pydock", "biofigure", "python"}


def test_only_admins_remove_images_and_only_unused_ones(podman, auth_client, user):
    version = tool_version("bwa", _bwa())
    bwa = PodmanClient.qualify_image_ref(version.pinned_ref)
    url = f"{URL}images/"
    services.select(user, ["protein"])
    assert auth_client.delete(url, {"refs": [bwa]}, format="json").status_code == 403

    user.is_staff = True
    user.save()
    services.select(user, ["dna-sequencing"])
    assert auth_client.delete(url, {"refs": [bwa]}, format="json").status_code == 409
    assert podman.removed == []

    services.select(user, ["protein"])
    response = auth_client.delete(url, {"refs": [bwa]}, format="json")
    assert response.data == {"removed": [bwa], "failed": []}
    assert podman.removed == [PodmanClient.qualify_image_ref(version.image_ref)]


def _bwa_item() -> dict | None:
    return next((i for i in images.image_report() if "bwa:" in i["label"]), None)


def test_images_are_found_by_digest_and_other_tags_are_kept(podman, user, other_user):
    for someone in (user, other_user):
        services.select(someone, ["protein"])
    version = tool_version("bwa", _bwa())
    ref = PodmanClient.qualify_image_ref(version.pinned_ref)

    # The tag now names another image: the pinned one is not here.
    podman.images[:] = [_local([version.image_ref], ["dnalinux/bwa@sha256:new"])]
    assert not _bwa_item()["downloaded"]
    assert not _bwa_item()["removable"]

    # Only someone else's tag: here, but not Tonina's to remove.
    podman.images[:] = [_local(["localhost/mine:1"], [version.pinned_ref])]
    assert _bwa_item()["downloaded"]
    assert not _bwa_item()["removable"]

    podman.images[:] = [
        _local(["localhost/mine:1", version.pinned_ref], [version.pinned_ref])
    ]
    assert images.remove_images([ref]) == {"removed": [ref], "failed": []}
    assert podman.removed == [ref]


def test_copies_of_replaced_digests_can_be_removed(podman, user):
    version = tool_version("bwa", _bwa())
    old = "docker.io/dnalinux/bwa@sha256:old"
    podman.images[:] = [
        _local([version.pinned_ref], [version.pinned_ref]),
        _local([old], [old]),
        _local(["docker.io/dnalinux/bwa:my-build"], ["dnalinux/bwa@sha256:mine"]),
        _local(["docker.io/library/python@sha256:old"]),
    ]
    assert [i["ref"] for i in images.image_report() if i["removable"]] == [old]
    # The same image under an old and a current digest is in use.
    podman.images[:] = [_local([old, version.pinned_ref], [old, version.pinned_ref])]
    assert [i["ref"] for i in images.image_report() if i["removable"]] == []


def _bwa() -> str:
    return next(v.version for v in current_versions() if v.tool.slug == "bwa")


def test_download_queues_only_missing_images(podman, auth_client, monkeypatch):
    queued = []
    podman.images[:] = []
    monkeypatch.setattr(images._executor, "submit", lambda fn, ref: queued.append(ref))
    monkeypatch.setattr(images, "_pulls", {})
    response = auth_client.post(f"{URL}single-cell/download-images/")
    assert response.status_code == 202
    assert response.data["queued"] == queued
    assert any("scrnaseq_r_workflow@sha256:" in ref for ref in queued)
    assert not any("pydock" in ref for ref in queued)
    # Asking again does not download twice.
    assert auth_client.post(f"{URL}single-cell/download-images/").data["queued"] == []


def test_starter_file_is_next_to_the_tool_catalog():
    assert Path(settings.DNALINUX_STARTER_CATALOGS_PATH).is_file()
