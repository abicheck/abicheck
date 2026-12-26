"""Compiler-resolved template argument names in live and stored comparisons."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.model import Fact
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.template_argument_names import TYPES, header
from abiforge.run.single_factors import run
from formal.experiments.simple_template_names import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def test_qualified_template_arguments_preserve_return_identity(tmp_path: Path) -> None:
    old, qualified, changed = [
        build(
            tmp_path / label,
            state,
            "clang++",
            "-std=c++2c",
            "clang",
            make_header=header,
            types=TYPES,
        )[0]
        for label, state in (
            ("old", (0, 1, 0)),
            ("qualified", (0, 1, 3)),
            ("changed", (1, 1, 2)),
        )
    ]
    alias = build(
        tmp_path / "alias",
        (0, 1, 0),
        "clang++",
        "-std=c++2c",
        "clang",
        make_header=lambda state: header(state, alias_control=True),
        types=("Choice<Alias>", TYPES[1]),
    )[0]

    def compare(*args: str | Path) -> tuple[int, str, list]:
        report = tmp_path / "report.json"
        result = run(
            abicheck_command("compare", *args, "-o", f"json={report}"),
            tmp_path,
            check=False,
        )
        assert report.is_file(), result.stderr
        data = json.loads(report.read_text(encoding="utf-8"))
        return (
            result.returncode,
            data["verdict"],
            sorted(
                (
                    change["kind"],
                    change["symbol"],
                    change["old_value"],
                    change["new_value"],
                )
                for change in data["changes"]
                if change["kind"] != "inline_body_changed"
            ),
        )

    def expected(return_type: str) -> tuple[int, str, list]:
        return (
            4,
            "BREAKING",
            [
                (kind, "_Z5firstv", TYPES[0], return_type)
                for kind in ("func_return_changed", "template_return_type_changed")
            ],
        )

    assert compare(old, qualified) == (0, "NO_CHANGE", [])
    assert compare(old, changed) == expected(TYPES[1])
    assert compare(old, alias) == expected("Choice<Alias>")
    assert compare(
        old.parent / "libboxes.so",
        qualified.parent / "libboxes.so",
        "--header",
        f"old={old.parent / 'api.hpp'}",
        "--header",
        f"new={qualified.parent / 'api.hpp'}",
        "--set",
        "compile.frontend=clang",
        "--set",
        "compile.std=c++26",
    ) == (0, "NO_CHANGE", [])

    legacy = load_snapshot(qualified)
    for function in legacy.declarations.functions:
        function.return_type_identities_fact = Fact.not_collected()
    stale = tmp_path / "legacy.json"
    save_snapshot(legacy, stale)
    assert compare(stale, qualified) == (0, "NO_CHANGE", [])
