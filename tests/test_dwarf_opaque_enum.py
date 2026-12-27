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
    # The debug layout holds definitions: `hidden_definition_compared` reads
    # an enum listed there as one whose values were compared.
    listed = {name: enum.members for name, enum in meta.enums.items()}
    assert listed == ({"E": {"A": 0}} if any(order) else {})
    assert not meta.enum_odr_conflicts


@pytest.mark.parametrize(
    "units", [u for n in (2, 3) for u in product(["opaque", "", "A"], repeat=n)]
)
def test_an_empty_definition_is_not_a_declaration(units: tuple[str, ...]) -> None:
    """``enum class E : int {}`` conflicts with ``{ A }`` in either unit order."""
    meta = DwarfMetadata(has_dwarf=True)
    for unit in units:
        attrs: dict[str, object] = {"DW_AT_name": "E", "DW_AT_byte_size": 4}
        if unit == "opaque":
            attrs["DW_AT_declaration"] = 1
        value = {"DW_AT_name": "A", "DW_AT_const_value": 0}
        members = [_Die("DW_TAG_enumerator", value)] if unit == "A" else []
        _process_enum(_Die("DW_TAG_enumeration_type", attrs, members), meta)
    assert bool(meta.enum_odr_conflicts) is ({"", "A"} <= set(units))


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


def _enumerators_gone(
    tmp_path: Path, compiler: str, units: tuple[str, ...]
) -> set[str]:
    if shutil.which(compiler) is None:
        pytest.skip(f"requires {compiler}")
    old = _library(tmp_path, compiler, "old", (DEFINED, DEFINED))
    new = _library(tmp_path, compiler, "new", units)
    out = tmp_path / "r.json"
    CliRunner().invoke(main, ["compare", old, new, "-o", f"json={out}"])
    changes = json.loads(out.read_text(encoding="utf-8"))["changes"]
    assert "type_removed" not in {c["kind"] for c in changes}
    return {c["symbol"] for c in changes if c["kind"] == "enum_member_removed"}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize(
    "units", [(DEFINED, DEFINED), (OPAQUE, DEFINED), (DEFINED, OPAQUE)]
)
def test_one_defining_unit_keeps_the_enumerators(
    tmp_path: Path, compiler: str, units: tuple[str, ...]
) -> None:
    assert _enumerators_gone(tmp_path, compiler, units) == set()


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize(
    ("units", "compared"),
    [((OPAQUE, OPAQUE), False), ((OPAQUE, DEFINED), True), ((DEFINED, OPAQUE), True)],
)
def test_a_hidden_enum_is_no_abi_break(
    tmp_path: Path, compiler: str, units: tuple[str, ...], compared: bool
) -> None:
    """The header hides the enumerators; debug information may still list them."""
    if shutil.which(compiler) is None:
        pytest.skip(f"requires {compiler}")
    args = []
    for side, enum, held in (
        ("old", DEFINED, (DEFINED, DEFINED)),
        ("new", OPAQUE, units),
    ):
        header = tmp_path / side / "api.hpp"
        header.parent.mkdir()
        header.write_text(f"{enum}\nint use0(E e);\nint use1(E e);\n")
        args += [
            _library(tmp_path, compiler, side, held),
            "--header",
            f"{side}={header}",
        ]
    out = tmp_path / "r.json"
    CliRunner().invoke(main, ["compare", *args, "-o", f"json={out}"])
    report = json.loads(out.read_text(encoding="utf-8"))
    kinds = {c["kind"] for c in report["changes"]}
    assert "type_became_opaque" in kinds
    assert "enum_member_removed" not in kinds
    assert ("layout_unverifiable" in kinds) is not compared
    assert report["verdict"] == "API_BREAK"


EMPTY = "enum class E : int {};"
#: One side's units, and whether its debug information lists the enumerators.
_SIDES = {
    "listed": ((DEFINED, DEFINED), True),
    "one unit": ((OPAQUE, DEFINED), True),
    "declared": ((OPAQUE, OPAQUE), False),
    "emptied": ((EMPTY, EMPTY), True),
}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize("stored", [False, True], ids=["live", "stored"])
def test_enumerators_are_compared_only_where_both_sides_list_them(
    tmp_path: Path, compiler: str, stored: bool
) -> None:
    """A declaration does not say that the enumerators are gone, or new."""
    if shutil.which(compiler) is None:
        pytest.skip(f"requires {compiler}")
    runner, operands = CliRunner(), {}
    for name, (units, _) in _SIDES.items():
        slug = name.replace(" ", "")
        operands[name] = _library(tmp_path, compiler, slug, units)
        if stored:
            dump = str(tmp_path / f"{slug}.json")
            done = runner.invoke(main, ["dump", operands[name], "-o", dump])
            assert done.exit_code == 0, done.output
            operands[name] = dump
    out = tmp_path / "r.json"
    for old, new in product(_SIDES, repeat=2):
        runner.invoke(
            main, ["compare", operands[old], operands[new], "-o", f"json={out}"]
        )
        report = json.loads(out.read_text(encoding="utf-8"))
        about = {c["kind"] for c in report["changes"] if c["symbol"].startswith("E")}
        seen = _SIDES[old][1] and _SIDES[new][1]
        full = {"listed", "one unit"}
        expected = set()
        if seen and (old in full) != (new in full):
            expected = {"enum_member_removed" if old in full else "enum_member_added"}
        elif not seen and old in full:
            expected = {"layout_unverifiable"}
        assert about == expected, (old, new, report["changes"])
        assert (report["verdict"] == "BREAKING") is (
            expected == {"enum_member_removed"}
        )
