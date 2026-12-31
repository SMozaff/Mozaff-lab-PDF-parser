"""A07: repository hygiene checks examine tracked files, not local caches."""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "tests/check_tracked_bytecode.py"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


@pytest.fixture
def checkout(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "tests").mkdir()
    shutil.copyfile(CHECK, tmp_path / "tests" / CHECK.name)
    shutil.copyfile(ROOT / ".gitignore", tmp_path / ".gitignore")
    return tmp_path


def check(root):
    return subprocess.run(
        [sys.executable, str(root / "tests" / CHECK.name)],
        cwd=root.parent, capture_output=True, text=True, timeout=30,
    )


def make(root, name):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"test")
    return p


def test_ci_checks_tracked_bytecode_before_release_validation():
    workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    step = "run: python tests/check_tracked_bytecode.py"
    assert step in workflow
    assert workflow.index(step) < workflow.index("run: python tests/release_gate.py")


def test_clean_checkout_and_ignored_local_caches_pass(checkout):
    for name in ("src/__pycache__/module.pyc", "module.pyc", "module.pyo"):
        make(checkout, name)
        assert git(checkout, "check-ignore", "--", name)
    make(checkout, "src/module.py")
    git(checkout, "add", ".")
    result = check(checkout)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", [
    "src/__pycache__/module.cpython-312.pyc",
    "legacy.pyc", "nested/optimized.pyo",
    "with spaces/cache.PYC", "nested/__pycache__/unexpected.txt",
])
def test_force_added_bytecode_rejected(checkout, name):
    make(checkout, name)
    git(checkout, "add", "-f", "--", name)
    result = check(checkout)
    assert result.returncode != 0
    assert name in result.stdout + result.stderr


def test_tracked_file_remains_rejected_when_missing_from_worktree(checkout):
    name = "legacy.pyc"
    p = make(checkout, name)
    git(checkout, "add", "-f", "--", name)
    p.unlink()
    assert check(checkout).returncode != 0
    git(checkout, "rm", "--cached", "--", name)
    assert check(checkout).returncode == 0


def test_missing_git_repository_fails_closed(tmp_path):
    (tmp_path / "tests").mkdir()
    shutil.copyfile(CHECK, tmp_path / "tests" / CHECK.name)
    result = check(tmp_path)
    assert result.returncode != 0
    assert "Git index" in result.stdout + result.stderr
