"""Release validation: run the complete suite and reject silent bypasses.

Used by the reusable test workflow, including the build workflow's prerequisite.
Only the explicitly optional real-LibreOffice round trip may be skipped.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANDATORY = frozenset({
    "tests/test_goldens.py::test_parser_output_matches_goldens",
    "tests/test_parser_against_tracker.py::test_parser_matches_tracker_except_known_divergences",
})
OPTIONAL = ("tests/test_formula_preservation.py::"
            "test_libreoffice_resaved_workbook_merges_and_preserves_formulas")


class ReleaseGate:
    def __init__(self, required=MANDATORY):
        self.required = frozenset(required)
        self.passed = set()
        self.problems = []

    def pytest_collectreport(self, report):
        if report.skipped:
            self.problems.append(f"Unexpected skipped collection: {report.nodeid}")

    def pytest_deselected(self, items):
        if items:
            self.problems.append(f"Unexpected deselection: {len(items)} test(s)")

    def pytest_runtest_logreport(self, report):
        if hasattr(report, "wasxfail"):
            self.problems.append(f"Unexpected expected-failure: {report.nodeid}")
        elif report.skipped:
            # A normal skip is represented as (path, line, reason). The one
            # explicitly allowed skip is valid only in the test's call phase.
            reason = report.longrepr
            if not (report.nodeid == OPTIONAL and report.when == "call"
                    and isinstance(reason, tuple)
                    and reason[-1] == "Skipped: LibreOffice is not installed"):
                self.problems.append(f"Unexpected skipped test: {report.nodeid}: {reason}")
        elif report.when == "call" and report.passed:
            self.passed.add(report.nodeid)

    def result(self, pytest_status):
        for nodeid in sorted(self.required - self.passed):
            self.problems.append(f"Mandatory test did not pass: {nodeid}")
        for problem in self.problems:
            print(f"Release gate: {problem}", flush=True)
        if pytest_status:
            return int(pytest_status)
        if self.problems:
            return 1
        print("Release gate: all mandatory reference tests passed; no unexpected skips or deselections.",
              flush=True)
        return 0


def main():
    # Test the committed examples, not a machine-specific override. Disable
    # injected pytest arguments/plugins, e.g. -k or --ignore from the shell.
    for key in ("OILAPP_SAMPLES", "PYTEST_ADDOPTS", "PYTEST_PLUGINS"):
        os.environ.pop(key, None)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.chdir(ROOT)
    import pytest

    gate = ReleaseGate()
    status = pytest.main(["-q", "-rs", str(ROOT / "tests")], plugins=[gate])
    return gate.result(status)


if __name__ == "__main__":
    raise SystemExit(main())
