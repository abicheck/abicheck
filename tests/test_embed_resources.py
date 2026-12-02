# SPDX-License-Identifier: Apache-2.0
"""Compiler-evaluated array values through header and snapshot comparisons."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model import embed_resources
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import run
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF releases"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def _save(root, standard, label):
    path = root / f"{label}.json"
    snap = snapshot(
        root / "libprobe.so",
        [root / "api.hpp"],
        version=label,
        is_cxx=True,
        backend="clang",
        gcc_options=standard,
    )
    assert snap.from_headers and snap.ast_producer == "clang"
    save_snapshot(snap, path)
    return path


def _check(root, old, new, expected):
    report = root / "report.json"
    result = run(
        abicheck_command(
            "compare",
            old,
            new,
            "--depth",
            "headers",
            "--contract",
            "all",
            "-o",
            f"json={report}",
        ),
        root,
        check=False,
    )
    data = json.loads(report.read_text())
    assert data["verdict"] == ("API_BREAK" if expected else "NO_CHANGE"), data
    assert result.returncode == (2 if expected else 0), result.stderr
    assert [
        (change["kind"], change["symbol"], change["old_value"], change["new_value"])
        for change in data["changes"]
    ] == expected


def _change(before, after):
    return [
        (
            "constant_changed",
            embed_resources.SUBJECT,
            f"0x{before.hex()}",
            f"0x{after.hex()}",
        )
    ]


def test_unsigned_byte_array_records_compiler_evaluated_elements(tmp_path):
    root = tmp_path / "array"
    standard = "-std=c++20"
    declaration = (
        'extern "C" int anchor();\nnamespace fixture { '
        "inline constexpr unsigned char payload[11] = {1, 2, 3, 4, 5, 6, 7, 0, %s}; }\n"
    )
    build_release(root, "clang++", standard, declaration % "(1 << 7)")
    old = _save(root, standard, "old")
    (root / "api.hpp").write_text(declaration % "0x80")
    equivalent = _save(root, standard, "equivalent")
    (root / "api.hpp").write_text(declaration % "0x81")
    new = _save(root, standard, "new")
    _check(root, old, equivalent, [])
    prefix = bytes((*range(1, 8), 0))
    _check(root, old, new, _change(prefix + b"\x80\0\0", prefix + b"\x81\0\0"))


def test_saved_comparison_observes_resource_bytes_and_empty_fallback(tmp_path):
    standard = "-std=c++2c"
    (tmp_path / "data.bin").write_bytes(b"01")
    probe = run(
        ["clang++", standard, "-fsyntax-only", "-x", "c++", "-"],
        tmp_path,
        'constexpr unsigned char a[] = {\n#embed "data.bin" clang::offset(1)\n};\n',
        check=False,
    )
    if probe.returncode:
        pytest.skip("requires C++26 #embed and clang::offset")

    root = tmp_path / "embed"
    initial = (0, 0, 0)
    direct, filled, respelled = (1, 0, 0), (1, 1, 0), (1, 1, 3)
    build_release(
        root,
        "clang++",
        standard,
        embed_resources.header(initial),
        pedantic=False,
        resources=embed_resources.resources(initial),
    )

    def capture(state, label):
        for name, content in embed_resources.resources(state).items():
            path = root / name
            if path.read_bytes() != content:
                path.write_bytes(content)
        run(
            ["clang++", standard, "-fsyntax-only", "-x", "c++", "-"],
            root,
            embed_resources.client(state),
        )
        return _save(root, standard, label)

    first = capture(initial, "first")
    second = capture(direct, "second")
    third = capture(filled, "third")
    (root / "api.hpp").write_text(embed_resources.header(respelled))
    fourth = capture(respelled, "fourth")
    content = embed_resources.initialized_bytes
    _check(root, first, second, _change(content(initial), content(direct)))
    _check(root, second, third, _change(content(direct), content(filled)))
    _check(root, third, fourth, [])
