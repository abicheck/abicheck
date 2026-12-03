# SPDX-License-Identifier: Apache-2.0
"""The import target join requires stable source coordinates and provenance."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from abicheck.extract.cache_dep_manifest import DepManifest, recording
from abicheck.extract.cache_input_digest import file_digest
from abicheck.extract.headers.clang.module_exports import primary_interface
from abicheck.extract.headers.clang.module_import_targets import (
    IMPORT_TARGETS,
    record_import_targets,
)


@pytest.mark.parametrize(
    ("preamble", "expected"),
    (
        ('module;\n#if(1)\n#include "dep.hpp"\n#else\n#define X 1\n#endif\n', "facade"),
        ('module;\n#line 80 "interface.cppm"\n', "facade"),
        ("module;\n#if(1)\n", None),
        ("module;\n#endif\n", None),
        ("module;\n#define X \\\n", None),
        ("// ignored \\\n", None),
    ),
)
def test_primary_interface_is_discovered_only_outside_preamble_directives(
    tmp_path: Path, preamble: str, expected: str | None
) -> None:
    source = tmp_path / "entry.cppm"
    source.write_text(preamble + "export module facade;\n", encoding="utf-8")
    assert primary_interface(source) == expected


@pytest.mark.parametrize(
    "case",
    (
        "valid",
        "other-file",
        "wrong-owner",
        "wrong-column",
        "missing-import",
        "edited",
        "compiler-error",
    ),
)
def test_import_targets_require_matching_ast_and_source(
    tmp_path: Path, case: str
) -> None:
    source = tmp_path / "entry.cppm"
    source.write_text("export module facade;\nexport import :api;\nimport core;\n")
    manifest = DepManifest({str(source): file_digest(str(source))})
    output = tmp_path / "text.ast"
    root = {
        "kind": "TranslationUnitDecl",
        IMPORT_TARGETS: {"stale": "must disappear"},
        "inner": [
            {"kind": "ImportDecl", "isImplicit": True},
            {
                "kind": "ExportDecl",
                "inner": [
                    {
                        "kind": "ImportDecl",
                        "id": "0x1",
                        "loc": {"file": str(source), "line": 2, "col": 8},
                    }
                ],
            },
            {
                "kind": "ImportDecl",
                "id": "0x2",
                "loc": {"file": str(source), "line": 3, "col": 1},
            },
        ],
    }
    owner = "other" if case == "wrong-owner" else "facade"
    filename = source.with_name("other.cppm") if case == "other-file" else source
    column = 7 if case == "wrong-column" else 8
    lines = [
        f"|-ImportDecl 0x31 <{filename}:2:{column}, col:16> col:8 in {owner} facade:api\n"
    ]
    if case != "missing-import":
        lines.append("`-ImportDecl 0x32 <line:3:1, col:8> col:1 in facade core\n")

    def run_ast(
        cmd: list[str], *, timeout: int, on_created: Callable[[Path], None]
    ) -> subprocess.CompletedProcess[str]:
        assert cmd == ["clang++", "-ast-dump", str(source)]
        assert timeout > 0
        output.write_text("".join(lines), encoding="utf-8")
        on_created(output)
        if case == "edited":
            source.write_text("export module wrong;\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 1 if case == "compiler-error" else 0)

    with recording() as evidence:
        record_import_targets(
            root,
            [source],
            lambda file: ["clang++", "-ast-dump=json", str(file)],
            run_ast,
            manifest,
        )
    assert not output.exists()
    if case == "valid":
        assert root[IMPORT_TARGETS] == {"0x1": "facade:api", "0x2": "core"}
    elif case in {"edited", "compiler-error"}:
        assert IMPORT_TARGETS not in root
        assert evidence.manifest() is None
    else:
        assert root[IMPORT_TARGETS] == {}
