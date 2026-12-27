# SPDX-License-Identifier: Apache-2.0
"""Debug info GCC before 8 wrote at link time, from its optimizer's types."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.dumper import dump
from abicheck.extract import dwarf_optimizer_units
from abicheck.extract.dwarf_linked import _string_table_header
from abicheck.extract.dwarf_member_functions import ExportMatch, is_unemitted_structor
from abicheck.extract.dwarf_optimizer_units import (
    is_member_function_pointer,
    is_optimizer_producer,
)
from abicheck.extract.dwarf_variable_alignment import _states_alignments
from abicheck.extract.dwarf_vector_passing import register_bytes
from abicheck.model import AbiSnapshot
from abicheck.model.debug_vocabulary import FRONT_END, vocabulary_gaps

_GNU_ELF = pytest.mark.skipif(
    not sys.platform.startswith("linux") or shutil.which("objcopy") is None,
    reason="Requires GCC and objcopy on an ELF host",
)

_CXX = """
struct Base {{ int b; }};
template <class T> struct Box {{ T v; }};
struct Rec {base} {{ int d; Box<int> box; }};
{variadic}
int use(Rec *r) {{ return r->d; }}
"""


@pytest.mark.parametrize(
    ("producer", "link_time"),
    [
        ("GNU GIMPLE 7.5.0 -mtune=generic -flto", True),
        ("GNU GIMPLE 4.9.4 -g", True),
        ("GNU GIMPLE 8.5.0 -g", False),
        ("GNU GIMPLE 13.3.0 -g", False),
        ("GNU C++14 7.5.0 -flto", False),
        ("clang version 7.0.1", False),
        ("", False),
        (None, False),
    ],
)
def test_only_old_link_time_units_are_from_the_optimizer(
    producer: str | None, link_time: bool
) -> None:
    assert is_optimizer_producer(producer) is link_time


def test_switches_of_a_whole_link_place_no_vector() -> None:
    switches = "-march=x86-64 -mavx512f"
    assert register_bytes(f"GNU C17 7.5.0 {switches}") == (64, 64)
    assert register_bytes(f"GNU GIMPLE 7.5.0 {switches}") is None


@pytest.mark.parametrize(
    ("producer", "states"),
    [
        ("GNU C11 7.5.0 -g", True),
        ("GNU C11 6.5.0 -g", False),  # no DW_AT_alignment yet
        ("GNU C11 7.5.0 -g -gstrict-dwarf", False),
        ("GNU C11 13.3.0 -g", True),
    ],
)
def test_who_states_an_alignment_before_dwarf_5(producer: str, states: bool) -> None:
    value = SimpleNamespace(value=producer.encode())
    top = SimpleNamespace(attributes={"DW_AT_producer": value})
    unit = SimpleNamespace(get_top_DIE=lambda: top, header={"version": 4})
    top.cu = unit
    assert _states_alignments(unit) is states


def _build(home: Path, name: str, producer: str | None, **parts: str) -> AbiSnapshot:
    """The library, its units claiming to come from *producer*."""
    source = home / f"{name}.cpp"
    source.write_text(_CXX.format(**parts))
    assembly, library = source.with_suffix(".s"), home / f"lib{name}.so"
    run = ["g++", "-g", "-O2", "-fPIC"]
    subprocess.run([*run, "-S", source, "-o", assembly], check=True)
    if producer:
        text, count = re.subn(r"GNU C\+\+\d+ [\d.]+", producer, assembly.read_text())
        assert count
        assembly.write_text(text)
    subprocess.run([*run, "-shared", assembly, "-o", library], check=True)
    return dump(library, [], [], name, "c++")


_WITH = {"base": ": Base", "variadic": "int log(int, ...) { return 0; }"}


@_GNU_ELF
@pytest.mark.integration
def test_what_a_link_time_unit_omits_is_unknown_not_absent(tmp_path: Path) -> None:
    old = _build(tmp_path, "old", "GNU GIMPLE 7.5.0", **_WITH)
    assert FRONT_END in vocabulary_gaps(old)
    assert old.dump_provenance is not None
    reasons = old.dump_provenance["extraction_limitations"]
    assert any("before 8" in reason for reason in reasons)
    record = next(t for t in old.declarations.types if t.name == "Rec")
    assert not record.bases_fact.is_present
    use = next(f for f in old.declarations.functions if f.name == "use")
    assert use.is_variadic is None


@_GNU_ELF
@pytest.mark.integration
@pytest.mark.parametrize("swapped", [False, True])
def test_a_link_time_unit_and_a_full_one_state_one_library(
    tmp_path: Path, swapped: bool
) -> None:
    sides = [
        _build(tmp_path, "old", "GNU GIMPLE 7.5.0", **_WITH),
        _build(tmp_path, "new", None, **_WITH),
    ]
    old, new = reversed(sides) if swapped else sides
    changes = compare(old, new).changes
    assert not [c for c in changes if c.symbol and not c.symbol.startswith("lib")]


def test_a_member_pointer_whose_qualifiers_never_end_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ring = _Die("DW_TAG_const_type")
    ring.offset = 7  # type: ignore[attr-defined]
    this = _Die("DW_TAG_formal_parameter")
    function = _Die("DW_TAG_subroutine_type", None, this)
    pointer = _Die("DW_TAG_pointer_type")
    member = _Die("DW_TAG_member", b"__pfn")
    seen = iter([pointer, function, pointer])  # then the ring, for ever
    monkeypatch.setattr(
        dwarf_optimizer_units, "resolve_type_die", lambda *_: next(seen, ring)
    )
    die = _Die("DW_TAG_structure_type", None, member)
    with pytest.raises(ValueError, match="do not end"):
        dwarf_optimizer_units.member_function(die, None)


class _Die:
    def __init__(self, tag: str, name: bytes | None = None, *children: Any) -> None:
        self.tag = tag
        self.attributes = {"DW_AT_name": SimpleNamespace(value=name)} if name else {}
        self._children = children

    def iter_children(self) -> Any:
        return iter(self._children)


def _member(name: bytes) -> _Die:
    return _Die("DW_TAG_member", name)


_PAIR = (_member(b"__pfn"), _member(b"__delta"))


@pytest.mark.parametrize(
    ("die", "expected"),
    [
        (_Die("DW_TAG_structure_type", None, *_PAIR), True),
        (_Die("DW_TAG_structure_type", b"named", *_PAIR), False),
        (_Die("DW_TAG_union_type", None, *_PAIR), False),
        (_Die("DW_TAG_structure_type", None, *_PAIR, _member(b"x")), False),
        (_Die("DW_TAG_structure_type", None, *reversed(_PAIR)), False),
        (_Die("DW_TAG_structure_type"), False),
    ],
)
def test_the_structure_behind_a_member_function_pointer(
    die: _Die, expected: bool
) -> None:
    assert is_member_function_pointer(die) is expected


@pytest.mark.parametrize("letter", ["C", "D"])
@pytest.mark.parametrize("variant", "124")
def test_an_instance_without_code_adds_no_structor(letter: str, variant: str) -> None:
    name, exported = f"_ZN1r{letter}{variant}Ev", {f"_ZN1r{letter}1Ev"}
    copy = SimpleNamespace(attributes={"DW_AT_abstract_origin": 1})
    code = SimpleNamespace(attributes={**copy.attributes, "DW_AT_low_pc": 1})
    assert is_unemitted_structor(copy, name, ExportMatch.DEMANGLED, exported)
    assert not is_unemitted_structor(code, name, ExportMatch.DEMANGLED, exported)
    assert not is_unemitted_structor(copy, name, ExportMatch.DEMANGLED, set())


@pytest.mark.parametrize("order", ["little", "big"])
@pytest.mark.parametrize("base", [0, 24])
def test_a_string_offsets_table_with_and_without_a_header(
    order: Any, base: int
) -> None:
    def words(*values: int, width: int = 4) -> bytes:
        return b"".join(v.to_bytes(width, order) for v in values)

    before = bytes(base)
    tag = (5).to_bytes(2, order) + b"\0\0"
    entries = words(0, 5, 9)
    narrow = before + words(4 + len(entries)) + tag + entries
    assert _string_table_header(narrow, base, order) == 8
    wide = before + b"\xff" * 4 + words(28, width=8) + tag + words(0, 5, 9, width=8)
    assert _string_table_header(wide, base, order) == 16
    # GCC 7 and 8: entries alone, the second string five bytes in.
    assert _string_table_header(before + entries, base, order) == 0
    assert _string_table_header(before, base, order) == 0


@_GNU_ELF
@pytest.mark.integration
def test_a_split_unit_whose_string_table_has_no_header(tmp_path: Path) -> None:
    found = []
    for name in ("full", "bare"):
        home = tmp_path / name
        home.mkdir()
        (home / "a.c").write_text(
            "struct S { int a; };\nint f(struct S *s) { return 0; }\n"
        )
        run = ["gcc", "-gdwarf-5", "-gsplit-dwarf", "-fPIC"]
        subprocess.run([*run, "-c", "a.c"], cwd=home, check=True)
        subprocess.run([*run, "-shared", "a.o", "-o", "liba.so"], cwd=home, check=True)
        if name == "bare":
            section = ".debug_str_offsets.dwo"
            table = home / "table"
            copy = ["objcopy", f"--dump-section={section}={table}", "a.dwo", "copy"]
            subprocess.run(copy, cwd=home, check=True)
            table.write_bytes(table.read_bytes()[8:])
            copy = ["objcopy", f"--update-section={section}={table}", "a.dwo"]
            subprocess.run(copy, cwd=home, check=True)
        found.append(dump(home / "liba.so", [], [], "1", "c"))
    full, bare = found
    assert [f.name for f in bare.declarations.functions] == ["f"]
    assert compare(full, bare).changes == []
