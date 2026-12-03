"""Own qualifiers and nested type IDs in exported trailing returns."""

from __future__ import annotations

import json
import shutil
import sys
from itertools import product
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.nofun_declarators import TYPES, header
from abiforge.run.single_factors import run
from formal.experiments.simple_template_names import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang++", "castxml", "nm")),
        reason="requires Clang, CastXML and binutils",
    ),
]


def test_nested_return_reference_does_not_change_the_factory_qualifier(
    tmp_path: Path,
) -> None:
    old, new = [
        build(
            tmp_path / side,
            state,
            "clang++",
            "-std=c++2c",
            "clang",
            make_header=header,
            types=TYPES,
        )[0]
        for side, state in (("old", (0, 0, 0)), ("new", (1, 0, 3)))
    ]
    updated = load_snapshot(new)
    first = next(fn for fn in updated.declarations.functions if fn.name == "first")
    assert first.return_type == TYPES[1]
    assert first.ref_qualifier == ""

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
            ),
        )

    expected = (
        4,
        "BREAKING",
        [
            ("func_return_changed", "_Z5firstv", *TYPES),
            ("return_pointer_level_changed", "_Z5firstv", "1", "0"),
        ],
    )
    assert compare(old, new) == expected
    assert (
        compare(
            old.parent / "libboxes.so",
            new.parent / "libboxes.so",
            "--header",
            f"old={old.parent / 'api.hpp'}",
            "--header",
            f"new={new.parent / 'api.hpp'}",
            "--set",
            "compile.frontend=clang",
            "--set",
            "compile.std=c++26",
        )
        == expected
    )

    first.ref_qualifier = "&"
    stale = tmp_path / "legacy.json"
    save_snapshot(updated, stale)
    assert compare(stale, new) == (0, "NO_CHANGE", [])


def test_noexcept_before_arrow_belongs_to_the_factory(tmp_path: Path) -> None:
    types = ("int (*)(int)", "int (*)(int) noexcept")
    for outer, inner in product((False, True), repeat=2):
        prefix = " noexcept" if outer else ""
        contents = (
            "static int callback(int x) noexcept { return x; }\n"
            f"auto first(){prefix} -> {types[inner]} {{ return callback; }}\n"
            "auto second() -> int (*)(int) { return callback; }\n"
        )
        root = tmp_path / f"{int(outer)}-{int(inner)}"
        stored, _ = build(
            root,
            (int(inner), 0, 0),
            "clang++",
            "-std=c++17",
            "clang",
            make_header=lambda _: contents,
            types=types,
        )
        expression = (
            '#include "api.hpp"\n'
            "extern decltype(first()) cb;\n"
            f"static_assert(noexcept(first()) == {str(outer).lower()});\n"
            f"static_assert(noexcept(cb(0)) == {str(inner).lower()});\n"
        )
        run(
            [
                "clang++",
                "-std=c++17",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            root,
            expression,
        )
        clang = load_snapshot(stored)
        castxml = snapshot(
            root / "libboxes.so",
            [root / "api.hpp"],
            version=root.name,
            is_cxx=True,
            backend="castxml",
            gcc_options="-std=c++17",
        )
        assert castxml.ast_producer == "castxml"
        for recorded in (clang, castxml):
            first = next(
                fn for fn in recorded.declarations.functions if fn.name == "first"
            )
            assert first.is_noexcept == outer
