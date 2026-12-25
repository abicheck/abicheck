# SPDX-License-Identifier: Apache-2.0
"""An enum that debug information only declares is present without enumerators."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from itertools import product
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.dwarf_metadata import _process_enum
from abicheck.model.dwarf_facts import DwarfMetadata
from tests.test_dwarf_metadata_coverage import _Die

DEFINED = "enum class E : int { A, B, C };"
OPAQUE = "enum class E : int;"


@pytest.mark.parametrize(
    "order", [o for n in (1, 2, 3) for o in product([True, False], repeat=n)]
)
def test_a_declaration_never_hides_a_definition(order: tuple[bool, ...]) -> None:
    meta = DwarfMetadata(has_dwarf=True)
    for defined in order:
        attrs: dict[str, object] = {"DW_AT_name": "E", "DW_AT_byte_size": 4}
        members = []
        if defined:
            value = {"DW_AT_name": "A", "DW_AT_const_value": 0}
            members = [_Die("DW_TAG_enumerator", value)]
        else:
            attrs["DW_AT_declaration"] = 1
        _process_enum(_Die("DW_TAG_enumeration_type", attrs, members), meta)
    assert meta.enums["E"].underlying_byte_size == 4
    assert meta.enums["E"].members == ({"A": 0} if any(order) else {})
    assert not meta.enum_odr_conflicts


def _library(tmp_path: Path, compiler: str, name: str, units: tuple[str, ...]) -> str:
    sources = []
    for i, enum in enumerate(units):
        src = tmp_path / f"{name}{i}.cpp"
        src.write_text(f"{enum}\nint use{i}(E e) {{ return static_cast<int>(e); }}\n")
        sources.append(str(src))
    lib = tmp_path / f"lib{name}.so"
    cmd = [compiler, "-g", "-shared", "-fPIC", *sources, "-o", str(lib)]
    subprocess.run(cmd, check=True)
    return str(lib)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize(
    ("units", "expected"),
    [
        ((DEFINED, DEFINED), set()),
        ((OPAQUE, DEFINED), set()),
        ((DEFINED, OPAQUE), set()),
        ((OPAQUE, OPAQUE), {"E::A", "E::B", "E::C"}),
    ],
)
def test_enumerators_are_gone_only_when_no_unit_defines_them(
    tmp_path: Path, compiler: str, units: tuple[str, ...], expected: set[str]
) -> None:
    if shutil.which(compiler) is None:
        pytest.skip(f"requires {compiler}")
    old = _library(tmp_path, compiler, "old", (DEFINED, DEFINED))
    new = _library(tmp_path, compiler, "new", units)
    out = tmp_path / "r.json"
    CliRunner().invoke(main, ["compare", old, new, "-o", f"json={out}"])
    changes = json.loads(out.read_text(encoding="utf-8"))["changes"]
    gone = {c["symbol"] for c in changes if c["kind"] == "enum_member_removed"}
    assert gone == expected
    assert "type_removed" not in {c["kind"] for c in changes}
