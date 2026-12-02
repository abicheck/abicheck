# SPDX-License-Identifier: Apache-2.0
"""Compare exact saved enum parameters at one C export."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abiforge.model.elaborated_enum_parameters import client, expected_findings
from abiforge.run.single_factors import run
from formal.experiments.elaborated_enum_parameters import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF releases"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm")),
        reason="requires GCC, Clang and binutils",
    ),
]


@pytest.mark.parametrize(
    ("backend", "depth"),
    (("clang", "headers"), ("castxml", "headers"), ("clang", "source")),
)
def test_elaborated_enum_parameter_survives_saved_compare(tmp_path, backend, depth):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")

    def capture(label, state, *, hidden=False):
        root = tmp_path / label
        path = build(
            root,
            state,
            "c++20",
            "g++",
            backend,
            hidden=hidden,
            depth=depth,
        )
        run(
            [
                "clang",
                "-std=c++20",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            root,
            client(state),
        )
        return path

    def check(old, new, pair):
        out = tmp_path / "report.json"
        compared = run(
            abicheck_command(
                "compare",
                old,
                new,
                "--depth",
                depth,
                "--contract",
                "all",
                "-o",
                f"json={out}",
            ),
            tmp_path,
            check=False,
        )
        assert compared.returncode == (4 if pair else 0), compared.stderr
        result = json.loads(out.read_text())
        assert result["verdict"] == ("BREAKING" if pair else "NO_CHANGE")
        assert [
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in result["changes"]
        ] == (expected_findings(*pair) if pair else [])

    west, west_rooted, east = (0, 0, 0), (0, 0, 1), (1, 0, 0)
    old, equivalent, changed = (
        capture("west", west),
        capture("rooted", west_rooted),
        capture("east", east),
    )
    check(old, equivalent, None)
    check(old, changed, (west, east))
    check(changed, old, (east, west))

    ref, pointer = (0, 2, 3), (0, 1, 2)
    check(capture("ref", ref), capture("pointer", pointer), (ref, pointer))
    check(
        capture("hidden", west, hidden=True),
        capture("hidden-rooted", west_rooted, hidden=True),
        None,
    )
