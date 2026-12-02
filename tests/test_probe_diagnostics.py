"""Source coordinates in structured compiler diagnostics."""

from __future__ import annotations

import json

import pytest

from abicheck.model.probe_matrix import structured_probe_error
from abicheck.probe_harness import parse_probe_spec


def test_sarif_uses_indexed_artifacts_and_selects_the_first_located_error() -> None:
    report = {
        "version": "2.1.0",
        "runs": [
            {
                "artifacts": [{"location": {"uri": "public%20header.hpp"}}],
                "results": [
                    {"level": "error", "message": {"text": "driver setup error"}},
                    {
                        "level": "error",
                        "message": {"text": "missing member\nsecond line"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"index": 0},
                                    "region": {"startLine": 5, "startColumn": 9},
                                }
                            }
                        ],
                    },
                ],
            }
        ],
    }
    assert structured_probe_error(json.dumps(report)) == (
        "SARIF",
        "public header.hpp:5:9: error: missing member",
    )


@pytest.mark.parametrize(
    ("uri", "line", "headline"),
    (
        ("api.hpp", None, None),
        ("api.hpp", 0, None),
        ("api.hpp", True, None),
        ("api.hpp", "5", None),
        ("<command-line>", 5, None),
        ("%3Cstdin%3E", 5, "<stdin>:5: error: missing member"),
    ),
)
def test_sarif_requires_an_actual_source_line(
    uri: str, line: object, headline: str | None
) -> None:
    report = {
        "version": "2.1.0",
        "runs": [
            {
                "results": [
                    {
                        "level": "error",
                        "message": {"text": "missing member"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": uri},
                                    "region": {"startLine": line},
                                }
                            }
                        ],
                    }
                ]
            }
        ],
    }
    assert structured_probe_error(json.dumps(report)) == ("SARIF", headline)


def test_probe_spec_allows_contracts_and_stderr_sarif() -> None:
    flags = ("-std=c++26", "-fcontracts", "-fdiagnostics-format=sarif-stderr")
    spec = {
        "name": "contracts",
        "configurations": [{"id": "gcc", "compiler": "g++-16", "flags": list(flags)}],
        "probes": [{"name": "consumer", "headers": [], "body": "int main() {}"}],
    }
    assert parse_probe_spec(spec).configurations[0].flags == flags
    spec["configurations"][0]["flags"][-1] = "-fdiagnostics-format=sarif-file"
    with pytest.raises(ValueError, match="disallowed"):
        parse_probe_spec(spec)
