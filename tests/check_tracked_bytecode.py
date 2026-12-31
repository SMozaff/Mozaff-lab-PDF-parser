"""Fail CI if Python bytecode or cache directories enter the Git index."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    try:
        # Check the intended checkout, not an enclosing repository or an
        # arbitrary current working directory. Git uses slash-separated paths.
        prefix = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "--show-prefix"],
            stderr=subprocess.PIPE,
        )
        if prefix.strip():
            raise ValueError("expected the repository root")
        tracked = subprocess.check_output(
            ["git", "-C", str(ROOT), "ls-files", "--cached", "-z"],
            stderr=subprocess.PIPE,
        )
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"Cannot inspect Git index: {exc}", file=sys.stderr)
        return 1

    # NUL separation handles spaces and unusual filenames. Compare bytes and
    # case-insensitively to catch cache files on both Linux and Windows.
    bad = []
    for path in tracked.split(b"\0"):
        normalized = path.lower()
        if (b"__pycache__" in normalized.split(b"/")
                or normalized.endswith((b".pyc", b".pyo"))):
            bad.append(path)
    if bad:
        print("Tracked Python bytecode/cache files must be removed from the Git index:", file=sys.stderr)
        for path in sorted(set(bad)):
            print(f"  {path!r}", file=sys.stderr)
        return 1
    print("Git index: no tracked Python bytecode or cache files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
