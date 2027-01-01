"""Checks on the skill files that the assistant and Hermes or OpenClaw users read."""
import re
from pathlib import Path

import yaml

from apps.agent.skills import run_skill_prompt

REPO = Path(__file__).resolve().parents[2]
BIOPYTHON = REPO / "skills" / "hermes" / "biopython" / "SKILL.md"


def test_podman_options_come_before_the_image():
    # Podman passes what follows the image to the container as its command.
    wrong = re.compile(r"(?:podman|docker) run[^|\n]* dnalinux/[\w./:-]+ -(?:v|w|e|i)\b")
    found = [
        f"{path.relative_to(REPO)}: {line}"
        for path in sorted((REPO / "skills").glob("*/*/SKILL.md"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if wrong.search(line)
    ]
    assert found == []


def test_biopython_skill_names_every_biopython_tool():
    catalog = yaml.safe_load(
        (REPO / "tool-catalog" / "tools.yaml").read_text(encoding="utf-8")
    )
    (tool,) = [tool for tool in catalog["tools"] if tool["slug"] == "biopython"]
    text = BIOPYTHON.read_text(encoding="utf-8")
    listed = re.findall(r"^\| `([^`]+)` \|", text, re.MULTILINE)
    versions = [str(version["version"]) for version in tool["versions"]]
    assert sorted(name for name in listed if name[0].isdigit()) == sorted(versions)


def test_biopython_skill_is_loaded_whole(settings):
    settings.DNALINUX_SKILLS_DIR = REPO / "skills" / "hermes"
    settings.DNALINUX_ENABLED_SKILLS = ["*"]
    text = BIOPYTHON.read_text(encoding="utf-8")
    assert text in run_skill_prompt("biopython")


def test_biopython_skills_keep_the_k_dense_notice():
    for tree in ("hermes", "openclaw"):
        folder = REPO / "skills" / tree / "biopython"
        notice = (folder / "LICENSE-K-Dense.txt").read_text(encoding="utf-8")
        assert "Copyright (c) 2025 K-Dense Inc." in notice
        assert "Permission is hereby granted, free of charge" in notice
        skill = (folder / "SKILL.md").read_text(encoding="utf-8")
        assert "Copyright (c) 2025 K-Dense Inc." in skill
        assert "(LICENSE-K-Dense.txt)" in skill
