# SPDX-License-Identifier: Apache-2.0
"""Type facts and evidence gaps for joined C declarators."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from xml.etree.ElementTree import Element

import pytest

from abicheck.extract.cache_dep_manifest import DepManifest
from abicheck.extract.headers.castxml.type_resolution import (
    pointer_depth_uncached,
    top_level_param_kind,
    type_name_uncached,
)
from abicheck.extract.headers.clang.c_typeof_probe import (
    C_TYPEOF_GAP_KEY,
    record_c_typeof_declarators,
)
from abicheck.model import ParamKind


@pytest.mark.parametrize(
    ("joined", "display", "depth"),
    [
        ("int (*)[4]", "int[4]*", 1),
        ("long (**)[3][2]", "long[3][2]**", 2),
        ("int (*)(long)", "int (*)(long)", 1),
        ("int[4]", "int[4]", 0),
        ("int", "int", 0),
        (None, "Unimplemented", 0),
    ],
)
def test_joined_declarator_has_consistent_kind_and_depth(
    joined: str | None, display: str, depth: int
) -> None:
    node = Element("Unimplemented", type_class="TypeOfExpr")
    ctx: Any = SimpleNamespace(
        resolve={"type": node}.get, vector_spellings={"type": joined} if joined else {}
    )
    assert type_name_uncached(ctx, "type") == display
    assert pointer_depth_uncached(ctx, "type") == depth
    assert top_level_param_kind(ctx, "type") == (
        ParamKind.POINTER if depth else ParamKind.VALUE
    )


@pytest.mark.parametrize("tag", ["struct", "union"])
def test_skipped_field_alias_keeps_gap(tmp_path: Path, tag: str) -> None:
    field = {
        "kind": "FieldDecl",
        "type": {"qualType": "typeof(x) *const *"},
        "name": "slot",
    }
    root: dict[str, Any] = {
        "inner": [
            {
                "kind": "RecordDecl",
                "name": "Packet",
                "tagUsed": tag,
                "inner": [
                    field,
                    dict(field, name="bits", isBitfield=True),
                    dict(field, name=""),
                    dict(field, name="invalid.name"),
                ],
            }
        ]
    }
    sources = []

    def run_ast(
        cmd: list[str], *, on_created: Any, timeout: int
    ) -> subprocess.CompletedProcess[str]:
        sources.append(Path(cmd[-1]).read_text())
        output = tmp_path / "ast.json"
        output.write_text("")
        on_created(output)
        return subprocess.CompletedProcess(cmd, 0)

    record_c_typeof_declarators(
        root, [], lambda path: ["clang", str(path)], run_ast, DepManifest()
    )
    (source,) = sources
    assert source.count("typedef") == 1
    assert f"__typeof__((({tag} Packet *)0)->slot)" in source
    assert "!defined(Packet)" in source and "!defined(slot)" in source
    assert root[C_TYPEOF_GAP_KEY]
