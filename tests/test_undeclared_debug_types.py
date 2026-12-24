# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Giving headers never makes a private type's change disappear.

A debug type no supplied header declares used to be dropped twice before a
finding existed: from the snapshot, by the dump-time dependency filter, and
from the ``dwarf`` detector, by the header scope. ``--contract all`` then
answered ``NO_CHANGE`` for a pair that broke without headers.

The oracle is the headerless comparison of the same two layouts, plus a
hand-written table of the change each case makes.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.checker_types import DiffResult
from abicheck.cli import main
from abicheck.compare.debug_type_scope import debug_layout_scope
from abicheck.model import AbiSnapshot, Function
from abicheck.model.declarations import Param
from abicheck.model.dwarf_facts import DwarfMetadata, EnumInfo, FieldInfo, StructLayout
from abicheck.model.entities import EnumMember, EnumType, RecordType, TypeField
from abicheck.model.vocabulary import ScopeOrigin
from abicheck.workflows.dump.dependency_scope import (
    scope_snapshot_excluding_dependencies,
)


def _record(name: str, *fields: tuple[str, str, int], union: bool = False):
    """A layout of 4-byte members given as ``(name, type, offset)``."""
    size = 4 if union else 4 * len(fields)
    return StructLayout(
        name=name,
        byte_size=size,
        is_union=union,
        fields=[
            FieldInfo(name=n, type_name=t, byte_offset=o, byte_size=4)
            for n, t, o in fields
        ],
    )


def _enum(name: str, **members: int) -> EnumInfo:
    return EnumInfo(name=name, underlying_byte_size=4, members=members)


A, B = ("a", "int", 0), ("b", "int", 4)
#: case -> (old layout, new layout, a kind the change must be reported as)
_CHANGES = {
    "grew": (_record("priv", A), _record("priv", A, B), "type_size_changed"),
    "shrank": (_record("priv", A, B), _record("priv", A), "type_field_removed"),
    "reordered": (
        _record("priv", A, B),
        _record("priv", ("b", "int", 0), ("a", "int", 4)),
        "type_field_offset_changed",
    ),
    "retyped": (
        _record("priv", A),
        _record("priv", ("a", "float", 0)),
        "type_field_type_changed",
    ),
    "union": (
        _record("priv", A, ("b", "int", 0), union=True),
        _record("priv", A, union=True),
        "union_field_removed",
    ),
    "enum_value": (
        _enum("priv", ONE=1),
        _enum("priv", ONE=2),
        "enum_member_value_changed",
    ),
    "enum_removed": (
        _enum("priv", ONE=1, TWO=2),
        _enum("priv", ONE=1),
        "enum_member_removed",
    ),
}


def _debug(*layouts: StructLayout | EnumInfo) -> DwarfMetadata:
    return DwarfMetadata(
        has_dwarf=True,
        structs={x.name: x for x in layouts if isinstance(x, StructLayout)},
        enums={x.name: x for x in layouts if isinstance(x, EnumInfo)},
    )


def _header_record(name: str, *fields: tuple[str, str, int], **kw) -> RecordType:
    return RecordType(
        name=name.rsplit("::", 1)[-1],
        qualified_name=name,
        kind="struct",
        size_bits=None if kw.get("is_opaque") else 32 * len(fields),
        fields=[TypeField(name=n, type=t, offset_bits=o * 8) for n, t, o in fields],
        source_header="/inc/pub.h",
        origin=ScopeOrigin.PUBLIC_HEADER,
        **kw,
    )


def _snap(
    version: str,
    *layouts: StructLayout | EnumInfo,
    types: tuple[RecordType, ...] = (),
    enums: tuple[EnumType, ...] = (),
    takes: str = "int",
) -> AbiSnapshot:
    """A header-aware snapshot: ``run`` is its one public function."""
    return AbiSnapshot(
        library="lib.so",
        version=version,
        functions=[
            Function(
                name="run",
                mangled="run",
                return_type="int",
                params=[Param(name="x", type=takes)],
                source_header="/inc/pub.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            )
        ],
        types=list(types),
        enums=list(enums),
        dwarf=_debug(*layouts),
        from_headers=True,
    )


def _compare(old: AbiSnapshot, new: AbiSnapshot, mode: str | None, **kw) -> DiffResult:
    if mode is not None:
        kw |= {"contract_evaluation": True, "contract_mode": mode}
    return compare(copy.deepcopy(old), copy.deepcopy(new), **kw)


def _named(changes, name: str = "priv") -> set[str]:
    return {
        c.kind.value
        for c in changes
        if c.symbol == name or c.symbol.startswith(f"{name}::")
    }


#: The binary-only run states a removed union member twice, once per type tier.
_RAW_TWINS = {"struct_field_removed"}

_PUB = _record("pub", A)
#: What the headers declare besides ``run``: nothing, a record, an enum, both.
_HEADERS = {
    "no_types": ((), ()),
    "record": ((_header_record("pub", A),), ()),
    "enum": ((), (EnumType(name="mode", members=[EnumMember("ON", 1)]),)),
}


@pytest.mark.parametrize("headers", _HEADERS)
@pytest.mark.parametrize("case", _CHANGES)
def test_every_contract_sees_the_private_change(case: str, headers: str) -> None:
    before, after, kind = _CHANGES[case]
    types, enums = _HEADERS[headers]
    old = _snap("1", _PUB, before, types=types, enums=enums)
    new = _snap("2", _PUB, after, types=types, enums=enums)

    bare = _compare(old, new, "all")
    assert kind in _named(bare.changes)
    assert bare.verdict is Verdict.BREAKING

    public = _compare(old, new, "public")
    assert _named(public.changes) == set()
    assert _named(public.out_of_surface_changes) == _named(bare.changes)
    assert {c.surface_exclusion_reason for c in public.out_of_surface_changes} == {
        "non-public-type"
    }
    assert public.verdict is Verdict.NO_CHANGE

    # The default (no contract named) keeps the public answer.
    assert _compare(old, new, None).verdict is Verdict.NO_CHANGE


@pytest.mark.parametrize("case", _CHANGES)
def test_the_findings_are_the_headerless_ones(case: str) -> None:
    before, after, _ = _CHANGES[case]
    old, new = _snap("1", _PUB, before), _snap("2", _PUB, after)

    def _headerless(snap: AbiSnapshot) -> AbiSnapshot:
        from abicheck.compare.debug_layout_view import debug_layout_declarations

        types, enums = debug_layout_declarations(snap)
        return AbiSnapshot(
            library=snap.library,
            version=snap.version,
            types=types,
            enums=enums,
            dwarf=snap.declarations.debug_layout,
        )

    binary = compare(_headerless(old), _headerless(new), scope_to_public_surface=False)
    with_headers = _compare(old, new, "all")
    assert _named(with_headers.changes) == _named(binary.changes) - _RAW_TWINS
    assert with_headers.verdict is binary.verdict


def test_a_committed_public_symbol_keeps_the_finding() -> None:
    before, after, kind = _CHANGES["grew"]
    result = _compare(
        _snap("1", before),
        _snap("2", after),
        "public",
        force_public_symbols={"priv"},
    )
    assert kind in _named(result.changes)


# --- controls: what must not be recorded as an undeclared type's change -------


def test_a_declared_type_is_reported_once_and_still_breaks() -> None:
    def side(version: str, *fields):
        return _snap(
            version,
            _record("pub", *fields),
            types=(_header_record("pub", *fields),),
            takes="pub",
        )

    result = _compare(side("1", A), side("2", A, B), "public")
    assert result.verdict is Verdict.BREAKING
    sizes = [c for c in result.changes if c.kind.value.endswith("size_changed")]
    assert [c.symbol for c in sizes] == ["pub"]
    assert not result.out_of_surface_changes


@pytest.mark.parametrize("gone_from", ["old", "new"])
def test_a_type_one_side_does_not_describe_is_not_a_change(gone_from: str) -> None:
    priv = _record("priv", A)
    old = _snap("1", *(() if gone_from == "old" else (priv,)))
    new = _snap("2", *(() if gone_from == "new" else (priv,)))
    assert _compare(old, new, "all").verdict is Verdict.NO_CHANGE


@pytest.mark.parametrize("name", ["std::__impl", "__gnu_cxx::node", "<lambda()>"])
def test_toolchain_and_anonymous_types_stay_out(name: str) -> None:
    result = _compare(
        _snap("1", _record(name, A)), _snap("2", _record(name, A, B)), "all"
    )
    assert not result.changes


def _inline_side(version: str, debug_name: str, *fields) -> AbiSnapshot:
    return _snap(
        version,
        _record(debug_name, *fields),
        types=(_header_record("ns::S", *fields),),
        takes="ns::S",
    )


def test_an_inline_namespace_type_is_not_reported_again() -> None:
    """castxml spells ``ns::v1::S`` as ``ns::S``: one type, one finding."""
    result = _compare(
        _inline_side("1", "ns::v1::S", A),
        _inline_side("2", "ns::v1::S", A, B),
        "public",
    )
    assert not _named(result.changes, "ns::v1::S")
    assert not _named(result.out_of_surface_changes, "ns::v1::S")
    assert result.verdict is Verdict.BREAKING


def test_a_private_namesake_of_a_declared_type_is_its_own_type() -> None:
    declared = (_header_record("ns::S", A),)
    result = _compare(
        _snap("1", _record("ns::S", A), _record("ns::impl::S", A), types=declared),
        _snap("2", _record("ns::S", A), _record("ns::impl::S", A, B), types=declared),
        "all",
    )
    assert "type_size_changed" in _named(result.changes, "ns::impl::S")
    assert not _named(result.changes, "S")


def test_a_type_the_headers_only_forward_declare_stays_opaque() -> None:
    handle = (_header_record("priv", is_opaque=True),)
    result = _compare(
        _snap("1", _record("priv", A), types=handle, takes="priv *"),
        _snap("2", _record("priv", A, B), types=handle, takes="priv *"),
        "all",
    )
    assert result.verdict is Verdict.NO_CHANGE


def test_the_exports_contract_excludes_what_no_declared_export_reaches() -> None:
    """Every export is declared, so a type no header names is unreachable and
    its change neither gates nor leaves the coverage incomplete."""
    from abicheck.model.elf_facts import ElfMetadata, ElfSymbol

    def side(version: str, layout: StructLayout) -> AbiSnapshot:
        snap = _snap(version, layout)
        snap.elf = ElfMetadata(symbols=[ElfSymbol(name="run")])
        return snap

    before, after, _ = _CHANGES["grew"]
    result = _compare(side("1", before), side("2", after), "exports")
    (finding,) = [c for c in result.changes if c.kind.value == "type_size_changed"]
    assert finding.contract_relevance is not None
    assert finding.contract_relevance.value == "PROVEN_OUT_OF_CONTRACT"
    assert result.verdict is Verdict.NO_CHANGE


# --- the dump-time half -------------------------------------------------------


def test_the_dependency_filter_keeps_the_librarys_own_undeclared_types() -> None:
    dep = RecordType(name="dep", kind="struct", source_header="/usr/include/dep.h")
    snap = _snap(
        "1",
        *(_record(n, A) for n in ("pub", "priv", "impl::T", "dep", "std::node")),
        _enum("priv_mode", ON=1),
        types=(_header_record("pub", A), dep),
    )
    scoped = scope_snapshot_excluding_dependencies(snap, header_roots=["/inc"])
    layout = scoped.declarations.debug_layout
    assert set(layout.structs) == {"pub", "priv", "impl::T"}
    assert set(layout.enums) == {"priv_mode"}


# --- compiled -----------------------------------------------------------------

_C = """
struct cache { int size;
#if V == 2
  int hits;
#endif
};
enum level { LOW = V };
union word { int i;
#if V == 1
  float f;
#endif
};
int use(struct cache *c, enum level l, union word *w) { return c->size + l + w->i; }
int run(int x) {
  struct cache c = {x}; union word w; w.i = x; return use(&c, LOW, &w);
}
"""


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF library")
@pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc")
def test_headers_do_not_change_what_contract_all_reports(tmp_path: Path) -> None:
    (tmp_path / "lib.c").write_text(_C)
    (tmp_path / "lib.h").write_text("int run(int x);\n")
    for v in ("1", "2"):
        subprocess.run(
            ["gcc", "-g", "-shared", "-fPIC", f"-DV={v}", "-o", f"v{v}.so", "lib.c"],
            cwd=tmp_path,
            check=True,
        )

    def run(*args: str) -> tuple[int, dict]:
        out = tmp_path / "out.json"
        operands = [str(tmp_path / "v1.so"), str(tmp_path / "v2.so")]
        res = CliRunner().invoke(
            main, ["compare", *operands, *args, "-o", f"json={out}"]
        )
        return res.exit_code, json.loads(out.read_text())

    def private(rows: list[dict]) -> set[tuple[str, str]]:
        owners = {"cache", "level", "word"}
        return {
            (c["kind"], c["symbol"])
            for c in rows
            if c["symbol"].split("::")[0] in owners and c["kind"] not in _RAW_TWINS
        }

    header = ("-H", str(tmp_path / "lib.h"))
    bare_exit, bare = run("--contract", "all")
    all_exit, everything = run(*header, "--contract", "all")
    public_exit, public = run(*header)

    assert {s.split("::")[0] for _, s in private(bare["changes"])} == {
        "cache",
        "level",
        "word",
    }
    assert private(everything["changes"]) == private(bare["changes"])
    assert (all_exit, bare_exit, public_exit) == (4, 4, 0)
    assert not private(public["changes"])
    ledger = public["surface_scope"]["out_of_surface_changes"]
    assert private(ledger) == private(bare["changes"])


@pytest.mark.parametrize("old_headers", [True, False])
@pytest.mark.parametrize("new_headers", [True, False])
def test_only_the_recording_caller_treats_an_undeclared_kind_as_out_of_scope(
    old_headers: bool, new_headers: bool
) -> None:
    """A caller that drops what the scope leaves out (the ``--depth binary``
    projection, the ``_BitInt`` detector) must get "unscoped" for a kind no
    header declares; otherwise the change is lost instead of recorded."""
    old = AbiSnapshot(library="l", version="1", from_headers=old_headers)
    new = AbiSnapshot(library="l", version="2", from_headers=new_headers)
    recorded = frozenset() if old_headers or new_headers else None
    assert debug_layout_scope(old, new) == (None, None)
    assert debug_layout_scope(old, new, undeclared_recorded=True) == (
        recorded,
        recorded,
    )
