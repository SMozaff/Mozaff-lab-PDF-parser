"""Copy the single canonical set of runtime resources into distribution wheels."""
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
RESOURCES = (
    "config/Oil_Analysis_PDF_Scanning_Manifest.json",
    "Oil_Analysis_Five_Projects_1405_PDF_Import.xlsx",
    "assets/icon.png",
    "assets/icon.ico",
    "assets/splash.png",
    "assets/fonts/Yekan.ttf",
)


class BuildWithResources(build_py):
    def resource_outputs(self):
        return [Path(self.build_lib) / "oilapp" / "_resources" / name
                for name in RESOURCES]

    def run(self):
        super().run()
        for name, target in zip(RESOURCES, self.resource_outputs()):
            self.mkpath(str(target.parent))
            self.copy_file(str(ROOT / name), str(target))

    def get_outputs(self, include_bytecode=True):
        return super().get_outputs(include_bytecode) + [
            str(target) for target in self.resource_outputs()
        ]


setup(cmdclass={"build_py": BuildWithResources})
