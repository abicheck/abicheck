# SPDX-License-Identifier: Apache-2.0
"""Saved comparisons distinguish promoted character values from spellings."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.character_literal_values import SUBJECT, client
from abiforge.run.single_factors import run
from formal.experiments.asm_declaration import build_release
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
def test_direct_character_promotion_survives_saved_compare(tmp_path, backend, depth):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")

    def capture(label, expression, expected, flag="-fsigned-char"):
        root = tmp_path / label
        build_release(
            root,
            f'extern "C" int anchor(); namespace fixture {{ inline constexpr int amount = {expression}; }}\n',
            "c++20",
            "g++",
        )
        for compiler in ("g++", "clang"):
            run(
                [
                    compiler,
                    "-std=c++20",
                    flag,
                    "-pedantic-errors",
                    "-fsyntax-only",
                    "-x",
                    "c++",
                    "-",
                ],
                root,
                client(expected),
            )
        database = root / "compile_commands.json"
        commands = json.loads(database.read_text())
        commands[0]["arguments"].insert(1, flag)
        database.write_text(json.dumps(commands))
        output = root / "snapshot.json"
        save_snapshot(
            snapshot(
                root / "libprobe.so",
                [root / "api.hpp"],
                version="1",
                is_cxx=True,
                backend=backend,
                gcc_options=f"-std=c++20 {flag}",
                sources=root if depth == "source" else None,
                build_info=database if depth == "source" else None,
            ),
            output,
        )
        return output

    def check(old, new, pair):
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
        assert compared.returncode == (2 if pair else 0), compared.stderr
        result = json.loads(out.read_text())
        expected = [("constant_changed", SUBJECT, *pair)] if pair else []
        assert result["verdict"] == ("API_BREAK" if pair else "NO_CHANGE")
        assert [
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in result["changes"]
        ] == expected

    signed = capture("signed", r"'\xff'", -1)
    integer = capture("integer", "-1", -1)
    unicode = capture("unicode", r"U'\u00ff'", 255)
    check(signed, integer, None)
    check(signed, unicode, ("-1", "255"))
    check(unicode, signed, ("255", "-1"))
    if depth == "headers":
        unsigned = capture("unsigned", r"'\xff'", 255, "-funsigned-char")
        check(unsigned, unicode, None)
        check(signed, unsigned, ("-1", "255"))
