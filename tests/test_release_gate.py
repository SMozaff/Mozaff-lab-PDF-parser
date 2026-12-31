"""A06: test the release gate with actual pytest subprocesses."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
GATE_DIR = ROOT / "tests"
REQUIRED = "test_reference.py::test_required"


def test_packaging_requires_the_same_commit_test_workflow():
    build = (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8")
    tests = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    assert "  workflow_call:" in tests
    assert "  validate:\n    uses: ./.github/workflows/tests.yml" in build
    assert "  build:\n    needs: validate" in build
    assert "continue-on-error:" not in build and "continue-on-error:" not in tests
    assert "run: python tests/release_gate.py" in tests
    assert build.count("if-no-files-found: error") == 3


def _run(tmp_path, source, *args, optional=None, expected=(REQUIRED,)):
    (tmp_path / "test_reference.py").write_text(source, encoding="utf-8")
    if optional is not None:
        directory = tmp_path / "tests"
        directory.mkdir()
        (directory / "test_formula_preservation.py").write_text(optional, encoding="utf-8")
    code = (
        "import sys, pytest; "
        f"sys.path.insert(0, {str(GATE_DIR)!r}); "
        "from release_gate import ReleaseGate; "
        f"gate = ReleaseGate(required={set(expected)!r}); "
        f"status = pytest.main({['-q', '-rs', *args, str(tmp_path)]!r}, plugins=[gate]); "
        "raise SystemExit(gate.result(status))"
    )
    env = os.environ.copy()
    for key in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        env.pop(key, None)
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    return subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=40)


def test_passing_required_reference_allowed(tmp_path):
    result = _run(tmp_path, "def test_required(): pass\n")
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("source,diagnostic", [
    ("def test_other(): pass\n", "Mandatory test did not pass"),
    ("import pytest\n@pytest.mark.skip(reason='unexpected')\ndef test_required(): pass\n",
     "Unexpected skipped test"),
    ("import pytest\n@pytest.mark.xfail(reason='unexpected')\ndef test_required(): assert False\n",
     "Unexpected expected-failure"),
    ("import pytest\npytest.skip('missing dependency', allow_module_level=True)\n",
     "Unexpected skipped collection"),
])
def test_gate_rejects_missing_or_bypassed_validation(tmp_path, source, diagnostic):
    result = _run(tmp_path, source)
    assert result.returncode != 0
    assert diagnostic in result.stdout + result.stderr


def test_gate_rejects_deselected_tests(tmp_path):
    result = _run(tmp_path, "def test_required(): pass\ndef test_other(): pass\n", "-k", "required")
    assert result.returncode != 0
    assert "Unexpected deselection" in result.stdout + result.stderr


@pytest.mark.parametrize("reason,allowed", [("LibreOffice is not installed", True), ("different reason", False)])
def test_only_exact_optional_libreoffice_skip_allowed(tmp_path, reason, allowed):
    result = _run(tmp_path, "def test_required(): pass\n", optional=(
        "import pytest\ndef test_libreoffice_resaved_workbook_merges_and_preserves_formulas():\n"
        f"    pytest.skip({reason!r})\n"
    ))
    assert (result.returncode == 0) == allowed, result.stdout + result.stderr
    if not allowed:
        assert "Unexpected skipped test" in result.stdout + result.stderr


def test_nonzero_pytest_status_never_becomes_success(tmp_path):
    result = _run(tmp_path, "def test_required(): pass\ndef test_other(): assert False\n")
    assert result.returncode != 0
    assert "1 failed" in result.stdout + result.stderr
