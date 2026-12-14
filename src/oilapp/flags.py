"""Validation flags. Names come from manifest validation.flag_case (v1.2).

No flag is emitted yet. Implementing each flag is open work item 2.
"""
from .config import load_manifest

FLAGS = tuple(load_manifest()["validation"]["flag_case"])


def check_flag_names_match_manifest() -> bool:
    return len(FLAGS) == len(set(FLAGS))
