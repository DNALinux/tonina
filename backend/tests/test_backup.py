"""deploy/backup.sh makes real backups from an install set up like a new one."""
import os
import shutil
import sqlite3
import subprocess
import tarfile
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    shutil.which("sqlite3") is None, reason="backup.sh needs the sqlite3 command"
)


def _make_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE sample (name TEXT)")
        connection.execute("INSERT INTO sample VALUES ('kept')")
    connection.close()


def _make_workspaces(root: Path) -> None:
    for name in ("data/reads.fastq", "s3/object.txt"):
        path = root / "w1" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content")


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "app"
    (root / "deploy").mkdir(parents=True)
    shutil.copy(REPO / "deploy" / "backup.sh", root / "deploy")
    shutil.copy(REPO / ".env.example", root / ".env")
    return root


def _backup(app: Path, tmp_path: Path, *args: str):
    # Run from a folder that is not part of the app, as cron does.
    return subprocess.run(
        ["bash", str(app / "deploy" / "backup.sh"), *args],
        cwd=tmp_path,
        env={"HOME": str(tmp_path / "home"), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
    )


def _check(dest: Path, workspaces: str) -> None:
    (database,) = dest.glob("db-*.sqlite3")
    connection = sqlite3.connect(database)
    assert connection.execute("SELECT name FROM sample").fetchall() == [("kept",)]
    connection.close()
    (archive,) = dest.glob("workspaces-*.tgz")
    with tarfile.open(archive) as tar:
        names = tar.getnames()
    assert f"{workspaces}/w1/data/reads.fastq" in names
    assert not [name for name in names if "/s3" in name]


def test_backup_with_the_default_settings(app, tmp_path):
    _make_database(app / "backend" / "db.sqlite3")
    _make_workspaces(tmp_path / "home" / "DNALinuxWorkspaces")

    result = _backup(app, tmp_path)

    assert result.returncode == 0, result.stderr
    _check(app / "backups", "DNALinuxWorkspaces")


def test_backup_uses_the_paths_in_env(app, tmp_path):
    _make_database(tmp_path / "my data" / "app.sqlite3")
    _make_workspaces(tmp_path / "home" / "work")
    with open(app / ".env", "a", encoding="utf-8") as env:
        env.write(f'DNALINUX_DB_PATH="{tmp_path}/my data/app.sqlite3"\n')
        env.write("DNALINUX_WORKSPACE_ROOT=~/work\n")

    result = _backup(app, tmp_path, str(tmp_path / "out"))

    assert result.returncode == 0, result.stderr
    _check(tmp_path / "out", "work")


def test_backup_deletes_only_its_own_old_files(app, tmp_path):
    _make_database(app / "backend" / "db.sqlite3")
    _make_workspaces(tmp_path / "home" / "DNALinuxWorkspaces")
    dest = tmp_path / "out"
    dest.mkdir()
    old = time.time() - 40 * 24 * 3600
    for name in ("db-old.sqlite3", "workspaces-old.tgz", "thesis.docx"):
        (dest / name).write_text("old")
        os.utime(dest / name, (old, old))

    result = _backup(app, tmp_path, str(dest))

    assert result.returncode == 0, result.stderr
    assert (dest / "thesis.docx").exists()
    assert not (dest / "db-old.sqlite3").exists()
    assert not (dest / "workspaces-old.tgz").exists()
