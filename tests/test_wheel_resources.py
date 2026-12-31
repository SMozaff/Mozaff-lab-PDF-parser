"""A14: build and install distributable wheels, not an editable source tree."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = (
    "config/Oil_Analysis_PDF_Scanning_Manifest.json",
    "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx",
    "assets/icon.png",
    "assets/icon.ico",
    "assets/splash.png",
    "assets/fonts/Yekan.ttf",
)


def run(args, cwd):
    result = subprocess.run([sys.executable, *args], cwd=cwd, text=True,
                            capture_output=True, timeout=120,
                            env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("from_sdist", [False, True])
def test_distributed_wheel_contains_and_loads_runtime_resources(tmp_path, from_sdist):
    project = tmp_path / "project"
    project.mkdir()
    shutil.copytree(ROOT / "src", project / "src",
                    ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    for name in ("pyproject.toml", "README.md", "setup.py", "MANIFEST.in"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, project / name)
    for name in RESOURCES:
        dest = project / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    # Runtime settings must never become distributable resources.
    (project / "config/ui.json").write_text('{"secret": "local only"}')
    source = project
    if from_sdist:
        sdists = tmp_path / "sdists"
        sdists.mkdir()
        run(["-c", "from setuptools import build_meta; import sys; "
             "build_meta.build_sdist(sys.argv[1])", str(sdists)], project)
        source = next(sdists.glob("*.tar.gz"))
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    run(["-m", "pip", "wheel", "--no-deps", "--no-build-isolation",
         "--no-index", "-w", str(wheels), str(source)], tmp_path)
    wheel = next(wheels.glob("*.whl"))
    with ZipFile(wheel) as archive:
        for name in RESOURCES:
            assert archive.read("oilapp/_resources/" + name) == (ROOT / name).read_bytes()
        assert not any(name.endswith("ui.json") for name in archive.namelist())
    installed = tmp_path / "installed"
    run(["-m", "pip", "install", "--no-deps", "--no-index", "--target",
         str(installed), str(wheel)], tmp_path)
    # Do not fall back to the source tree, even if this test's interpreter
    # contains the editable installation.
    outside = tmp_path / "unrelated-cwd"
    outside.mkdir()
    run(["-I", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from oilapp import config, parser, tracker
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFontDatabase, QPixmap
root = Path(sys.argv[1]) / 'oilapp' / '_resources'
assert config.ROOT == root, config.ROOT
assert config.load_manifest()['manifest']['id'] == 'tavankav_oil_analysis_report'
assert config.DEFAULT_SCHEMA_SOURCE == root / 'Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx'
tracker.derive_blank_template(config.DEFAULT_SCHEMA_SOURCE, Path('blank.xlsx'))
assert Path('blank.xlsx').is_file()
app = QApplication([])
assert QFontDatabase.addApplicationFont(str(root / 'assets/fonts/Yekan.ttf')) >= 0
for name in ('icon.png', 'splash.png'):
    assert not QPixmap(str(root / 'assets' / name)).isNull()
""", str(installed)], outside)
