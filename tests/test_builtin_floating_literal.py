# SPDX-License-Identifier: Apache-2.0
"""Separate declared types, actual rounding and spellings in saved reports."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.builtin_floating_literal import MANGLED, SUBJECT, header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from formal.experiments.builtin_floating_literal import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF releases"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm")),
        reason="requires GCC, Clang and binutils",
    ),
]


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_floating_types_and_values_survive_saved_compare(tmp_path, backend):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")
    support = "constexpr auto half = 0.5f16;\n"
    for compiler in ("g++", "clang"):
        probe = run(
            [
                compiler,
                "-std=c++23",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            support,
            check=False,
        )
        if probe.returncode:
            pytest.skip(f"{compiler} does not accept the C++23 f16 suffix")

    paths = {
        release: build(tmp_path / release, state, "c++23", "g++", backend)
        for release, state in (
            ("float", (0, 0, 0)),
            ("half", (2, 0, 0)),
            ("alias", (2, 0, 3)),
            ("rounded_float", (0, 1, 0)),
            ("rounded_half", (2, 1, 0)),
        )
    }

    def check(old, new, exit_code, expected):
        report = tmp_path / f"{old}-{new}.json"
        compared = run(
            abicheck_command(
                "compare",
                paths[old],
                paths[new],
                "--depth",
                "headers",
                "--contract",
                "all",
                "-o",
                f"json={report}",
            ),
            tmp_path,
            check=False,
        )
        assert compared.returncode == exit_code, compared.stderr
        data = json.loads(report.read_text())
        assert (
            data["verdict"]
            == {0: "NO_CHANGE", 2: "API_BREAK", 4: "BREAKING"}[exit_code]
        )
        assert sorted(
            (change["kind"], change["symbol"], change["old_value"], change["new_value"])
            for change in data["changes"]
            if change["kind"] != "var_alignment_changed"
        ) == sorted(expected)

    narrowing = ("var_type_changed", MANGLED, "const float", "const _Float16")
    # The library exports no ``amount``: each program holds the constant it was
    # built with, so another type ends only a rebuild.
    check("float", "half", 2, [narrowing])
    check("half", "alias", 0, [])
    check(
        "rounded_float",
        "rounded_half",
        2,
        [
            narrowing,
            ("constant_changed", SUBJECT, "0.10000000149011612", "0.0999755859375"),
        ],
    )
    check(
        "half",
        "rounded_half",
        2,
        [("constant_changed", SUBJECT, "0.5", "0.0999755859375")],
    )

    for label, token, bits in (
        ("positive_zero", "0.0f", 0),
        ("negative_zero", "-0.0f", 0x8000000000000000),
    ):
        root = tmp_path / label
        declaration = header((0, 0, 0)).replace("0.5f", token)
        api, library = build_release(root, "g++", "-std=c++23", declaration)
        for cc in ("g++", "clang"):
            run(
                [
                    cc,
                    "-std=c++23",
                    "-pedantic-errors",
                    "-fsyntax-only",
                    "-x",
                    "c++",
                    "-",
                ],
                root,
                '#include "api.hpp"\n'
                f"static_assert(__builtin_bit_cast(unsigned long long, "
                f"static_cast<double>({SUBJECT})) == {bits}ULL);\n",
            )
        path = root / "snapshot.json"
        save_snapshot(
            snapshot(
                library,
                [api],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options="-std=c++23",
            ),
            path,
        )
        paths[label] = path
    check(
        "positive_zero",
        "negative_zero",
        2,
        [("constant_changed", SUBJECT, "0.0", "-0.0")],
    )
