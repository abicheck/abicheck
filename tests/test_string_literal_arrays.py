# SPDX-License-Identifier: Apache-2.0
"""Stored comparisons of direct string arrays use all initialized bytes."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.string_literal_arrays import SUBJECT
from abiforge.run.single_factors import run
from formal.experiments.asm_declaration import build_release
from formal.experiments.string_literal_arrays import (
    build as build_string_release,
    check_pair,
)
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
def test_saved_string_array_comparison_uses_initialized_bytes(tmp_path, backend, depth):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")

    def capture(label, size, spelling, content):
        root = tmp_path / label
        build_release(
            root,
            f'extern "C" int anchor(); namespace fixture {{ inline constexpr char word[{size}] = {spelling}; }}\n',
            "c++20",
            "g++",
        )
        for compiler in ("g++", "clang"):
            checks = "\n".join(
                f"static_assert(static_cast<unsigned char>({SUBJECT}[{index}]) == {byte});"
                for index, byte in enumerate(content)
            )
            run(
                [
                    compiler,
                    "-std=c++20",
                    "-pedantic-errors",
                    "-fsyntax-only",
                    "-x",
                    "c++",
                    "-",
                ],
                root,
                '#include "api.hpp"\n' + checks + "\n",
            )
        path = root / "snapshot.json"
        save_snapshot(
            snapshot(
                root / "libprobe.so",
                [root / "api.hpp"],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options="-std=c++20",
                sources=root if depth == "source" else None,
                build_info=root / "compile_commands.json"
                if depth == "source"
                else None,
            ),
            path,
        )
        return path

    def check(old, new, change):
        out = tmp_path / "compare.json"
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
        assert compared.returncode == (2 if change else 0), compared.stderr
        data = json.loads(out.read_text())
        assert data["verdict"] == ("API_BREAK" if change else "NO_CHANGE")
        assert [
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in data["changes"]
        ] == ([("constant_changed", SUBJECT, *change)] if change else [])

    short = capture("short", 4, '"a"', b"a\0\0\0")
    explicit = capture("explicit", 4, r'"a\0"', b"a\0\0\0")
    changed = capture("changed", 4, r'"a\0b"', b"a\0b\0")
    check(short, explicit, None)
    check(short, changed, ("0x61000000", "0x61006200"))
    check(changed, short, ("0x61006200", "0x61000000"))

    # The high byte is in a second packed word. The final zero occupies a
    # partial third word and must survive in both saved snapshots.
    before = b"a\0BCDEFG\xff" + bytes(8)
    after = b"a\0BCDEFG\xfe" + bytes(8)
    left = capture("left", 17, r'"a\0BCDEFG\377"', before)
    right = capture("right", 17, r'"a\0BCDEFG\376"', after)
    check(left, right, (f"0x{before.hex()}", f"0x{after.hex()}"))


def test_wrapped_conditional_escapes_keep_compiler_cooked_bytes(tmp_path):
    plain, wrapped, changed = (0, 0, 0), (0, 0, 3), (1, 1, 3)
    snapshots = {
        state: build_string_release(
            tmp_path / label, state, "c++23", "g++", "clang", conditional=True
        )
        for label, state in (
            ("plain", plain),
            ("wrapped", wrapped),
            ("changed", changed),
        )
    }
    assert check_pair(snapshots, plain, wrapped, conditional=True)["findings"] == []
    assert check_pair(snapshots, wrapped, changed, conditional=True)["findings"] == [
        ("constant_changed", SUBJECT, "0xc3a91b00000000", "0xc3b87100000000")
    ]
