# SPDX-License-Identifier: Apache-2.0
"""Header comparison of dependent class-template specialization patterns."""

import json
import shutil
import subprocess
import sys

import pytest


@pytest.mark.integration
@pytest.mark.parametrize(
    ("primary_params", "partial_params", "pattern", "concrete", "qualified"),
    [
        ("class T", "class T", "T *", "int *", False),
        ("class T", "class T", "T const &", "int const &", False),
        (
            "class... T",
            "class T, class... Tail",
            "T *, Tail...",
            "int *, double",
            False,
        ),
        ("class T, int Rank", "class T", "T *, 1", "int *, 1", False),
        ("class T, int Rank", "class T", "T *, 1", "int *, 1", True),
    ],
)
def test_partial_specialization_field_loss_is_reported(
    tmp_path, primary_params, partial_params, pattern, concrete, qualified
):
    clang = shutil.which("clang++")
    if clang is None:
        pytest.skip("requires clang++")

    snapshots = []
    for side, field in (("old", "int removed;"), ("new", "")):
        header = tmp_path / f"{side}.hpp"
        specialization = (
            f"template<{partial_params}> struct "
            f"{'svs::' if qualified else ''}Node<{pattern}> {{ int retained; {field} }};"
        )
        header.write_text(
            f"namespace svs {{ template<{primary_params}> struct Node {{ int removed; }}; }}\n"
            + (specialization if qualified else f"namespace svs {{ {specialization} }}")
        )
        client = subprocess.run(
            [clang, "-x", "c++", "-fsyntax-only", "-"],
            input=f'#include "{header}"\nint main() {{ svs::Node<{concrete}> n; return n.removed; }}',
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
    assert "removed" in removals[0]["description"]
