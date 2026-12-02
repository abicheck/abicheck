# SPDX-License-Identifier: Apache-2.0
"""Compare source-only and binary-observable deletions in real C++26 builds."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.deleted_function_bodies import SYMBOLS
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.deleted_function_bodies import build, capture, check_pair
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF releases"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def test_saved_deleted_reason_reports_source_break_and_keeps_binary_break(tmp_path):
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("requires Clang C++26 mode")
    flag = f"-std={standard}"
    capability = run(
        ["clang++", flag, "-pedantic-errors", "-x", "c++", "-fsyntax-only", "-"],
        tmp_path,
        'void f() = delete("probe");\n',
        check=False,
    )
    if capability.returncode:
        pytest.skip("requires support for a message on a deleted function")

    old, before = build(tmp_path / "old", (True, True, 0), "clang++", flag)
    new, after = build(tmp_path / "new", (False, False, 1), "clang++", flag)
    raw, unchanged = build(tmp_path / "raw", (False, False, 2), "clang++", flag)
    assert (before, after, unchanged) == ((True, True), (False, False), (False, False))
    assert check_pair(new, raw, after, unchanged) == {
        "verdict": "NO_CHANGE",
        "findings": [],
    }

    invoke = ["clang++", flag, "-pedantic-errors"]
    client = tmp_path / "consumer.o"
    run(
        [*invoke, "-x", "c++", "-c", "-", "-o", client],
        old.parent,
        '#include "api.hpp"\n'
        "int main() { return fixture::first() + fixture::Value{}.second() + anchor() == 52 ? 0 : 1; }\n",
    )
    new_library = new.parent / "libprobe.so"
    run(["clang++", client, new_library, "-o", "frozen-header"], tmp_path)
    run([tmp_path / "frozen-header"], tmp_path)

    binary = tmp_path / "exported"
    binary.mkdir()
    library = binary / "libprobe.so"
    run(
        [*invoke, "-shared", "-fPIC", "-s", "-x", "c++", "-", "-o", library],
        old.parent,
        '#include "api.hpp"\nint anchor() { return fixture::first(); }\n',
    )
    symbols = run(["nm", "-D", "--defined-only", library], binary).stdout.splitlines()
    assert {line.split()[-1] for line in symbols} == {"anchor", SYMBOLS[0]}
    exported = capture(binary, old.parent / "api.hpp", library, flag)
    out_of_line = tmp_path / "binary-client.o"
    run(
        [*invoke, "-x", "c++", "-c", "-", "-o", out_of_line],
        tmp_path,
        f'int linked() asm("{SYMBOLS[0]}");\nint main() {{ return linked() == 3 ? 0 : 1; }}\n',
    )
    run(["clang++", out_of_line, library, "-o", "frozen-binary"], tmp_path)
    run([tmp_path / "frozen-binary"], tmp_path)
    failed_link = run(
        ["clang++", out_of_line, new_library, "-o", "missing-export"],
        tmp_path,
        check=False,
    )
    assert failed_link.returncode == 1 and "undefined reference" in failed_link.stderr
    assert "fixture::first" in failed_link.stderr or SYMBOLS[0] in failed_link.stderr

    reports = {}
    for operand, status, verdict, gate in (
        (old, 2, "API_BREAK", "potential_breaking"),
        (exported, 4, "BREAKING", "abi_breaking"),
    ):
        output = tmp_path / "compare.json"
        result = run(
            abicheck_command(
                "compare",
                operand,
                new,
                "--depth",
                "headers",
                "--contract",
                "public",
                "-o",
                f"json={output}",
            ),
            tmp_path,
            check=False,
        )
        report = json.loads(output.read_text())
        assert result.returncode == status, report
        assert report["verdict"] == verdict
        assert report["run_outcome"]["gate"] == gate
        reports[verdict] = {
            change["symbol"]: change.get("modulation_rule")
            for change in report["changes"]
            if change["kind"] == "func_deleted"
        }
    assert reports == {
        "API_BREAK": dict.fromkeys(SYMBOLS, "func_deleted.unexported_header"),
        "BREAKING": {SYMBOLS[0]: None, SYMBOLS[1]: "func_deleted.unexported_header"},
    }
