# SPDX-License-Identifier: Apache-2.0
"""Header comparison of dependent class-template specialization patterns."""

import json
import shutil
import subprocess
import sys

import pytest

from abiforge.model.partial_specializations import PATTERNS


@pytest.mark.integration
@pytest.mark.parametrize("pattern", PATTERNS, ids=lambda pattern: pattern.name)
def test_partial_specialization_field_loss_is_reported(tmp_path, pattern):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")

    snapshots = []
    for side in ("old", "new"):
        header = tmp_path / f"{side}.hpp"
        declarations = pattern.header(has_field=side == "old")
        if pattern.name == "partial-forwarded-integer" and side == "new":
            declarations = declarations.replace("Extent", "Length")
        header.write_text(declarations)
        client = subprocess.run(
            [clang, "-x", "c++", "-fsyntax-only", "-"],
            input=f'#include "{header}"\n{pattern.client}',
            text=True,
            capture_output=True,
            check=False,
        )
        assert (client.returncode == 0) == (side == "old"), client.stderr
        snapshot = tmp_path / f"{side}.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                "--depth",
                "headers",
                "-H",
                str(header),
                "--set",
                "compile.frontend=clang",
                "--set",
                "compile.lang=c++",
                "-o",
                str(snapshot),
            ],
            check=True,
        )
        snapshots.append(snapshot)

    report = tmp_path / "compare.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            *map(str, snapshots),
            "-o",
            f"json={report}",
        ],
        check=False,
    )
    changes = json.loads(report.read_text())["changes"]
    removals = [change for change in changes if change["kind"] == "type_field_removed"]
    assert len(removals) == 1
    symbol = removals[0]["symbol"]
    assert symbol.startswith("Node<")
    types = json.loads(snapshots[0].read_text())["sections"]["types"]["payload"][
        "types"
    ]
    record = next(record for record in types if record["name"] == symbol)
    assert record["entity_id"]["scope"] == [{"kind": "namespace", "name": "svs"}]
    if pattern.name == "partial-forwarded-integer":
        assert symbol.endswith(", non-type-parameter-0-1, false>")
    if pattern.name == "partial-forwarded-integers":
        assert symbol == (
            "Node<non-type-parameter-0-0, non-type-parameter-0-1, "
            "non-type-parameter-0-2, false>"
        )
    if pattern.sibling:
        assert symbol.endswith(f", {pattern.arguments.rsplit(' ', 1)[-1]}>")
        sibling_value = pattern.sibling.rsplit(" ", 1)[-1]
        assert any(record["name"].endswith(f", {sibling_value}>") for record in types)
    assert "removed" in removals[0]["description"]
