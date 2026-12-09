# SPDX-License-Identifier: Apache-2.0
"""Compare public enumerator values against an unchanged C++ consumer."""

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.diff_types import _diff_enums
from abicheck.model import AbiSnapshot, EnumMember
from abicheck.model.unnamed_enums import unnamed_enumerators
from abiforge.model.single_factors import HEADERS

CASES = (
    ("unnamed-enum-constant", {"omp_unassigned_thread"}),
    ("unnamed-enum-implicit-value", {"initial", "next"}),
    ("unnamed-enum-folded-bool", {"enabled", "next"}),
    ("unnamed-enum-regroup", set()),
    ("unnamed-enum-underlying-size", set()),
)
WIDTH_CHANGES = {
    "unnamed-enum-underlying-size": [("[enumerator version]", "1", "4")],
    "unnamed-enum-instantiated-width": [("[enumerator version]", "4", "1")],
}


def test_unnamed_enum_does_not_imply_removal_in_an_older_snapshot():
    new = AbiSnapshot(
        "lib.so",
        "2",
        enums=unnamed_enumerators([EnumMember("value", 1)], (), (), None),
        fact_generations=(144, 7, 0),
    )
    prior = AbiSnapshot("lib.so", "1", fact_generations=(143, 7, 0))
    assert _diff_enums(prior, new) == []
    assert _diff_enums(new, prior) == []


@pytest.mark.integration
@pytest.mark.parametrize(
    ("backend", "case", "changes"),
    [
        (backend, case, changes)
        for backend in ("clang", "castxml")
        for case, changes in CASES
    ]
    + [("clang", "unnamed-enum-instantiated-width", set())],
)
def test_unnamed_enum_public_constants(tmp_path, backend, case, changes):
    compiler = shutil.which("clang++")
    if compiler is None or (backend == "castxml" and shutil.which("castxml") is None):
        pytest.skip(f"requires clang++ and the {backend} header backend")

    edit = next(edit for edit in HEADERS if edit.name == case)
    snapshots = []
    for side, source in (("old", edit.before), ("new", edit.after)):
        directory = tmp_path / side
        directory.mkdir()
        header = directory / "api.hpp"
        header.write_text(source)
        build = subprocess.run(
            [
                compiler,
                "-std=c++17",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            input=f'#include "{header}"\n{edit.client}\n',
            text=True,
            capture_output=True,
            check=False,
        )
        assert (build.returncode == 0) == (side == "old" or edit.compatible), (
            build.stderr
        )
        snapshot = directory / "snapshot.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                "-H",
                str(header),
                "--set",
                f"compile.frontend={backend}",
                "--set",
                "compile.lang=c++",
                "--set",
                "compile.std=c++17",
                "-o",
                str(snapshot),
            ],
            check=True,
        )
        snapshots.append(snapshot)

    report = tmp_path / "compare.json"
    comparison = subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            *snapshots,
            "-o",
            f"json={report}",
        ],
        check=False,
    )
    assert comparison.returncode in (0, 1, 2, 4)
    result = json.loads(report.read_text())
    findings = {
        change["symbol"].rsplit("::", 1)[-1]
        for change in result["changes"]
        if change["kind"] == "enum_member_value_changed"
    }
    assert findings == changes
    enum_width_changes = [
        (change["symbol"].rsplit("::", 1)[-1], change["old_value"], change["new_value"])
        for change in result["changes"]
        if change["kind"] == "enum_underlying_size_changed"
    ]
    assert enum_width_changes == WIDTH_CHANGES.get(case, [])
    if edit.compatible:
        assert result["verdict"] == "NO_CHANGE"
