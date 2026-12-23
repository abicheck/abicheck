# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""``aggregate --discovered-only`` that analyzed nothing is not a pass.

The flag waives the gate on *missing* targets. An empty directory (a download
step that fetched nothing) used to report "coverage: complete" and exit 0.
ADR-065 D7: zero completed comparisons is never success.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main


def _aggregate(directory: Path) -> tuple[int, dict, str]:
    report = directory.parent / "aggregate.json"
    args = ["aggregate", str(directory), "--discovered-only"]
    result = CliRunner().invoke(main, [*args, "-o", f"json={report}"])
    text = CliRunner().invoke(main, args)
    assert text.exit_code == result.exit_code
    return result.exit_code, json.loads(report.read_text()), text.output


def _report(directory: Path, target: str, **document: object) -> None:
    body = {"target_id": target, "library": "lib.so", **document}
    (directory / f"abi-report-{target}.json").write_text(json.dumps(body))


_NOTHING = {
    "empty-directory": {},
    "unrelated-files": {"notes.txt": "x"},
    "report-without-a-verdict": {"abi-report-linux.json": '{"target_id": "linux"}'},
}


@pytest.mark.parametrize("files", list(_NOTHING.values()), ids=list(_NOTHING))
def test_nothing_analyzed_fails(tmp_path: Path, files: dict[str, str]) -> None:
    directory = tmp_path / "reports"
    directory.mkdir()
    for name, body in files.items():
        (directory / name).write_text(body)
    exit_code, document, text = _aggregate(directory)
    assert exit_code == 1
    assert document["status"] == "fail"
    assert document["compatibility"]["verdict"] is None
    assert document["coverage"]["status"] == "empty"
    assert document["coverage"]["blocking"] is True
    assert "nothing was compared" in text and "Passed" not in text


@pytest.mark.parametrize(
    ("verdict", "expected"), [("COMPATIBLE", 0), ("NO_CHANGE", 0), ("BREAKING", 4)]
)
def test_one_analyzed_report_decides_by_itself(
    tmp_path: Path, verdict: str, expected: int
) -> None:
    """Control: beside a report with no result, one real report is enough for
    a mode that declares no expected set."""
    directory = tmp_path / "reports"
    directory.mkdir()
    _report(directory, "linux", verdict=verdict)
    (directory / "abi-report-other.json").write_text('{"target_id": "other"}')
    exit_code, document, text = _aggregate(directory)
    assert exit_code == expected
    assert document["coverage"]["blocking"] is False
    assert "nothing was compared" not in text


def test_a_declared_set_keeps_its_own_rules(tmp_path: Path) -> None:
    directory = tmp_path / "reports"
    directory.mkdir()
    for policy, expected in (("fail", 1), ("warn", 0)):
        manifest = tmp_path / f"{policy}.json"
        manifest.write_text(
            json.dumps(
                {
                    "aggregate_manifest_version": "2.0",
                    "targets": [{"id": "linux", "required": True}],
                    "gate": {"missing_required": policy},
                }
            )
        )
        args = ["aggregate", str(directory), "--manifest", str(manifest)]
        assert CliRunner().invoke(main, args).exit_code == expected
