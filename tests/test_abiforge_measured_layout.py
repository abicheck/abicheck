# SPDX-License-Identifier: Apache-2.0
"""Two derived observations, held to a compiler that states them outright.

How a record is returned comes from Clang's IR (``sret`` or the register
types). Whether a record is packed comes from the attribute in the source.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.model.claim_fixtures import pairs
from abiforge.model.claims import Key, Profile
from abiforge.run.claim_campaign import build
from abiforge.run.claim_dwarf import DwarfReader, dwarf_evidence
from abiforge.run.claim_observers import observe

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or not all(shutil.which(t) for t in ("gcc", "clang", "readelf")),
        reason="requires Linux on x86-64, GCC, Clang and binutils",
    ),
]
_BODIES = {
    "ints": "int a; int b;",
    "tail": "long a; char b;",
    "mixed": "double a; int b;",
    "shared": "float a; int b;",
    "floats": "float a[2]; double b;",
    "three": "float a; float b; float c;",
    "pointer": "void *p; double d;",
    "nested": "struct { short a; char b; } i; float f;",
    "bits": "int a : 3; int b : 9; double c;",
    "long_double": "long double a;",
    "big": "long a[3];",
}
_PACKED = {
    "loose": ("char a; int b;", "packed", True),
    "loose_aligned": ("char a; int b;", "packed, aligned(4)", True),
    "tight": ("int a; int b;", "packed, aligned(4)", False),
    "natural": ("char a; int b;", "aligned(4)", False),
    "wide": ("char a; int b;", "aligned(16)", False),
}


def _source() -> tuple[str, str]:
    records = [f"struct {n} {{ {b} }};" for n, b in _BODIES.items()]
    records += [
        f"struct __attribute__(({how})) {n} {{ {body} }};"
        for n, (body, how, _) in _PACKED.items()
    ]
    names = [*_BODIES, *_PACKED]
    records += [f"struct {n} get_{n}(void);" for n in names]
    code = [
        f"struct {n} get_{n}(void) {{ struct {n} v = {{0}}; return v; }}" for n in names
    ]
    return "\n".join(records) + "\n", "\n".join(code) + "\n"


def _clang_says(header: str, code: str, work: Path) -> dict[str, str]:
    (work / "ir.c").write_text(header + code, encoding="utf-8")
    ir = subprocess.run(
        ["clang", "-target", "x86_64-linux-gnu", "-S", "-emit-llvm", "-o", "-", "ir.c"],
        cwd=work, check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    out = {}
    for line in ir.splitlines():
        match = re.match(r"define (?:dso_local )?(.*?) @(get_\w+)\((.*)", line)
        if not match:
            continue
        returned, name, rest = match.groups()
        if "sret" in rest:
            out[name] = "memory"
            continue
        parts = re.findall(r"<2 x float>|x86_fp80|float|double|i\d+|ptr", returned)
        kinds = [
            "X87"
            if p == "x86_fp80"
            else "SSE"
            if "float" in p or p == "double"
            else "INTEGER"
            for p in parts
        ]
        out[name] = "registers:" + ",".join(kinds)
    return out


@pytest.mark.parametrize("toolchain", ["gcc", "clang"])
def test_return_convention_and_packing_follow_the_compiler(
    tmp_path: Path, toolchain: str
) -> None:
    header, code = _source()
    pair = next(p for p in pairs() if p.lang == "c")
    side = replace(pair.old, header=header, source=code)
    built = build(pair, side, tmp_path / "lib", toolchain)
    facts = {
        key: value
        for item in observe(built, "old", tmp_path / "observe").evidence
        for key, value in item.facts.items()
    }
    truth = _clang_says(header, code, tmp_path)
    assert truth.keys() == {f"get_{n}" for n in (*_BODIES, *_PACKED)}
    assert set(truth.values()) >= {"memory", "registers:INTEGER", "registers:X87"}
    told = {n: facts.get(Key(n, "function.return_abi")) for n in truth}
    # ``wide`` ends in an eightbyte of padding only, which stays unmodelled.
    assert [n for n, way in told.items() if way is None] == ["get_wide"]
    assert told == truth | {"get_wide": None}
    assert {n: facts.get(Key(n, "record.packed")) for n in _PACKED} == {
        n: packed for n, (_, _, packed) in _PACKED.items()
    }
    # A bit-field has no address, so an unpacked look proves nothing here.
    assert Key("bits", "record.packed") not in facts


@pytest.mark.parametrize("order", [("wide", "narrow"), ("narrow", "wide")])
@pytest.mark.parametrize(
    ("wide", "narrow"),
    [
        ("struct R { char a; char b; int c; };", "struct R { char a; int c; };"),
        ("enum R { A, B, C };", "enum R { A, B };"),
    ],
)
def test_two_definitions_disagree_in_either_order(
    tmp_path: Path, order: tuple[str, str], wide: str, narrow: str
) -> None:
    """One lists a member the other lacks, and all they share is equal."""
    text = {"wide": wide, "narrow": narrow}
    files = []
    for i, name in enumerate(order):
        file = tmp_path / f"{i}.c"
        tag = text[name].split(" {")[0]
        file.write_text(f"{text[name]}\n{tag} v{i};\n", encoding="utf-8")
        files.append(str(file))
    library = tmp_path / "lib.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", "-o", str(library), *files], check=True
    )
    found = dwarf_evidence(library, "old", Profile("X86-64", 64))
    assert [k for k in found[0].facts if k.entity == "R"] == []
    assert "definitions disagree: R" in found[1]


def test_only_an_object_the_header_names_is_public(tmp_path: Path) -> None:
    base = next(p for p in pairs() if p.lang == "c++")
    header = "namespace n { extern int shown[]; } extern int bare;\n"
    code = "int n::shown[2], bare = 1; namespace n { int hidden = 1; } int own = 1;\n"
    built = build(
        base, replace(base.old, header=header, source=code), tmp_path / "lib", "gcc"
    )
    seen = observe(built, "old", tmp_path / "observe")
    names = {"_ZN1n5shownE", "bare", "_ZN1n6hiddenE", "own"}
    sized = {
        k.entity for e in seen.evidence for k in e.facts if k.aspect == "symbol.size"
    }
    assert names <= sized
    assert seen.public & names == {"_ZN1n5shownE", "bare"}


def test_siblings_below_ten_scopes_keep_their_own_names() -> None:
    """``readelf`` prints a nesting depth in decimal and an offset in hex."""
    lines = []
    for depth in range(12):
        tag = "DW_TAG_namespace" if depth else "DW_TAG_compile_unit"
        lines.append(f" <{depth}><{depth + 1:x}>: Abbrev Number: 1 ({tag})")
        lines.append(f"    <{depth + 1:x}>   DW_AT_name        : n{depth}")
    for offset, name in ((0x1A, "A"), (0x2B, "B")):
        lines.append(f" <12><{offset:x}>: Abbrev Number: 2 (DW_TAG_structure_type)")
        lines.append(f"    <{offset:x}>   DW_AT_name        : {name}")
    reader = DwarfReader("\n".join(lines))
    scope = "::".join(f"n{i}" for i in range(1, 12))
    names = [reader.qualified(reader.dies[offset]) for offset in (0x1A, 0x2B)]
    assert names == [f"{scope}::A", f"{scope}::B"]


@pytest.mark.parametrize(
    ("text", "placed"),
    [
        ("typedef enum { A, B } R; R v;", False),
        ("enum { A, B } v;", False),
        ("enum R { A, B }; enum R v;", True),
        ("enum R { A, B }; typedef enum R T; T v;", True),
    ],
)
def test_an_unnamed_enum_leaves_the_measurement_open(
    tmp_path: Path, text: str, placed: bool
) -> None:
    source, library = tmp_path / "a.c", tmp_path / "lib.so"
    source.write_text(text, encoding="utf-8")
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", "-o", str(library), str(source)], check=True
    )
    facts, gaps = dwarf_evidence(library, "old", Profile("X86-64", 64))
    assert (Key("R", "enum.value", "B") in facts.facts) == placed
    assert any("unplaced enum" in gap for gap in gaps) != placed


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
@pytest.mark.parametrize("order", [("A", "B"), ("B", "A"), ("A", "int"), ("int", "A")])
def test_units_may_write_one_member_type_differently(tmp_path, compiler, order):
    """Only the spelling is unknown then. Every measured fact stays."""
    sources = []
    for i, name in enumerate((*order, "A")):
        source = tmp_path / f"{i}.c"
        source.write_text(
            f"typedef int A; typedef int B; typedef int C;\n"
            f"struct R {{ {name} m; C n; }}; struct R r{i};\n"
        )
        sources.append(str(source))
    library = tmp_path / "lib.so"
    subprocess.run(
        [compiler, "-g", "-shared", "-fPIC", *sources, "-o", str(library)], check=True
    )
    evidence, gaps = dwarf_evidence(library, "old", Profile("x86-64", 64))
    facts = evidence.facts
    assert not gaps
    assert facts[Key("R", "field.offset", "n")] == 32
    assert facts[Key("R", "field.type", "m")] == facts[Key("R", "field.type", "n")]
    assert Key("R", "field.alias", "m") not in facts
    assert facts[Key("R", "field.alias", "n")] == ("alias:C", "C")
