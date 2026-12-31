"""Audit A05: release and test environments must use fixed build inputs."""
import re
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
HASH = re.compile(r"--hash=sha256:[a-f0-9]{64}")


def _locked(name):
    result = {}
    for line in (ROOT / "requirements" / name).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("-r "):
            for package, version in _locked(line[3:]).items():
                assert package not in result, package
                result[package] = version
            continue
        spec, sep, hashes = line.partition(" --hash=")
        assert sep and all(HASH.fullmatch(h) for h in ("--hash=" + hashes).split())
        req = Requirement(spec)
        pins = list(req.specifier)
        assert len(pins) == 1 and pins[0].operator == "==" and "*" not in pins[0].version
        package = canonicalize_name(req.name)
        assert package not in result, package
        result[package] = pins[0].version
    return result


def test_runtime_profile_is_shared_and_hash_locked():
    runtime = _locked("runtime.txt")
    assert set(runtime) >= {
        "pdfminer-six", "fonttools", "pdfplumber", "openpyxl", "pyside6", "pymupdf",
        "shiboken6", "pyside6-addons", "pyside6-essentials", "pyside6-pdf",
        "pyside6-webengine", "cryptography", "pypdfium2", "pillow", "cffi",
    }
    test = _locked("test.txt")
    build = _locked("build.txt")
    assert runtime.items() <= test.items() and runtime.items() <= build.items()
    assert {"pip", "setuptools", "pytest"} <= test.keys()
    assert {"pip", "setuptools", "pyinstaller", "pyinstaller-hooks-contrib"} <= build.keys()
    assert "pytest" not in build and "pyinstaller" not in test


def test_ci_uses_exact_python_and_action_revisions_and_isolated_locks():
    for name, profile in (("tests.yml", "test"), ("build.yml", "build")):
        workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        assert 'python: "3.12.16"' in workflow
        assert 'python: "3.12.10"' in workflow
        assert all(re.fullmatch(r"[a-f0-9]{40}", x) for x in re.findall(r"uses: [^@\s]+@([^\s]+)", workflow))
        assert "python -m venv .venv" in workflow
        assert f"-r requirements/{profile}.txt" in workflow
        assert "--require-hashes" in workflow
        assert "--no-deps" in workflow
        assert "--no-build-isolation" in workflow
        assert "python -m pip check" in workflow
        assert "pip install --upgrade pip" not in workflow
        assert "pip install pyinstaller" not in workflow


def test_appimage_inputs_are_versioned_and_verified():
    script = (ROOT / "packaging/appimage/build_appimage.sh").read_text(encoding="utf-8")
    assert "/continuous/" not in script
    assert "sha256sum -c" in script
    assert "--runtime-file" in script
    assert "1.9.1" in script and "20251108" in script
