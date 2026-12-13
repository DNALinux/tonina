import os

import pytest

from services.errors import InvalidPath
from services.paths import (
    canonical_path,
    join_relative,
    normalize_relative_path,
    parent_path,
    resolve_workspace_path,
)


def test_normalize_accepts_canonical_paths():
    assert normalize_relative_path("/workspace/data/reads.fq.gz") == "data/reads.fq.gz"
    assert normalize_relative_path("data/./reads.fq.gz") == "data/reads.fq.gz"
    assert normalize_relative_path("data//reads.fq.gz") == "data/reads.fq.gz"
    assert normalize_relative_path("data\\reads.fq.gz") == "data/reads.fq.gz"
    assert normalize_relative_path("", allow_empty=True) == ""


def test_normalize_rejects_escapes():
    for bad in ("../etc/passwd", "data/../../etc", "/etc/passwd", "data/\x00x"):
        with pytest.raises(InvalidPath):
            normalize_relative_path(bad)


def test_canonical_helpers():
    assert canonical_path("") == "/workspace"
    assert canonical_path("data/reads.fq.gz") == "/workspace/data/reads.fq.gz"
    assert parent_path("data/sub/file.txt") == "data/sub"
    assert join_relative("data", "file.txt") == "data/file.txt"


def test_resolve_rejects_symlink_escape(workspace):
    root = workspace_root_of(workspace)
    (root / "data").mkdir(exist_ok=True)
    os.symlink("/etc", root / "data" / "escape")
    with pytest.raises(InvalidPath):
        resolve_workspace_path(workspace, "data/escape/passwd", must_exist=True)


def workspace_root_of(workspace):
    from services.paths import workspace_root

    return workspace_root(workspace)
