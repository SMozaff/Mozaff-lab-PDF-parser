"""Compare current parser output with the frozen goldens (tests/golden).

C04: reference fixtures are committed under examples/ and tests/golden/.
Missing, malformed, or mismatched fixtures fail the test rather than skipping.
"""
import json

from reference_fixtures import (
    check_case_sets,
    collect_case_results,
    load_reference_fixtures,
)


def test_parser_output_matches_goldens():
    fixtures = load_reference_fixtures()
    got = collect_case_results(fixtures.pdfs)
    golden = fixtures.goldens
    check_case_sets(got.keys(), golden.keys())

    diffs = []
    for lid, (sha, case, flags) in got.items():
        g = golden[lid]
        if g["source_sha256"] != sha:
            diffs.append((lid, "source PDF changed"))
        if json.loads(json.dumps(case, default=str)) != g["case"]:
            diffs.append((lid, "case output changed"))
        if sorted(flags) != sorted(g["flags"]):
            diffs.append((lid, "flags changed", flags, g["flags"]))
    assert not diffs, diffs
