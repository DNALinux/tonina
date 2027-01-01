"""New installs copy .env.example, so it has to work for any user and folder."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

PATH_SETTINGS = {
    "DNALINUX_WORKSPACE_ROOT": "home/DNALinuxWorkspaces",
    "DNALINUX_S3_STATE_DIR": "home/.local/state/dnalinux-s3",
    "DNALINUX_FIGURES_STATE_DIR": "home/.local/state/dnalinux-figures",
    "DNALINUX_HERMES_CONFIG_PATH": "home/.hermes/config.yaml",
    "DNALINUX_SKILLS_DIR": "app/skills/hermes",
    "DNALINUX_CATALOG_PATH": "app/tool-catalog/tools.yaml",
    "DNALINUX_STARTER_CATALOGS_PATH": "app/tool-catalog/catalogs.yaml",
}


def test_env_example_has_no_paths_from_one_server():
    assert "/home/" not in (REPO / ".env.example").read_text(encoding="utf-8")


def test_new_install_uses_its_own_home_and_folder(tmp_path):
    shutil.copytree(REPO / "backend" / "config", tmp_path / "app" / "backend" / "config")
    shutil.copy(REPO / ".env.example", tmp_path / "app" / ".env")
    code = (
        "import json; from config import settings; "
        f"print(json.dumps({{n: str(getattr(settings, n)) for n in {list(PATH_SETTINGS)}}}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path / "app" / "backend",
        env={"HOME": str(tmp_path / "home"), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(result.stdout) == {
        name: str(tmp_path / path) for name, path in PATH_SETTINGS.items()
    }
