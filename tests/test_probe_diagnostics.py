"""Source coordinates in structured compiler diagnostics."""

from __future__ import annotations

import json

import pytest

from abicheck.diff_build_config import detect_consumer_probe_rejected
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.probe_matrix import (
    MatrixSnapshot,
    ProbeResult,
    structured_probe_error,
)
from abicheck.probe_harness import parse_probe_spec


def test_legacy_gcc_matrix_selects_the_first_source_error() -> None:
    caret = {"file": "api.hpp", "line": 5, "column": 9}
    diagnostic = [
        {"kind": "error", "message": "driver setup error", "locations": []},
        {"kind": "warning", "message": "incompatible option"},
        {"kind": "error", "message": "no caret", "locations": [{"start": caret}]},
        {
            "kind": "error",
            "message": "\x1b[31mprivate member\x1b[0m\nextra context",
            "locations": [{"caret": caret}],
        },
        {
            "kind": "error",
            "message": "follow-up error",
            "locations": [{"caret": {**caret, "line": 6}}],
        },
    ]
    common = {"configuration_id": "gcc", "probe_id": "read", "witness_digest": "same"}
    old = MatrixSnapshot(
        "lib", "1", "access", results=[ProbeResult(**common, object_path="gcc__read.o")]
    )
    rejected = ProbeResult(
        **common, error="compilation failed (rc=1): " + json.dumps(diagnostic)
    )
    new = MatrixSnapshot("lib", "2", "access", results=[rejected])
    changes = detect_consumer_probe_rejected(old, new)
    assert [(change.kind, change.symbol) for change in changes] == [
        (ChangeKind.CONSUMER_PROBE_REJECTED, "gcc/read")
    ]
    assert "api.hpp:5:9: error: private member" in changes[0].description
    assert "extra context" not in changes[0].description
    assert "\x1b" not in changes[0].description


@pytest.mark.parametrize(
    "diagnostic",
    ("[{", "[]", '{"version":"2.0"}', '{"version": "2.1.0", "runs": {}}', '{"runs": ['),
)
def test_truncated_or_empty_structured_output_has_no_located_error(
    diagnostic: str,
) -> None:
    format_name = "GCC JSON" if diagnostic.startswith("[") else "SARIF"
    assert structured_probe_error(diagnostic) == (format_name, None)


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
