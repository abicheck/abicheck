# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Contracts of the detector functions this survey changed, one per surviving
mutant of ``diff_symbols``, ``diff_types`` and ``diff_filtering``.

Expected findings are written out by hand from the C++ meaning of each edit.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest

import abicheck.diff_symbols as diff_symbols
from abicheck.checker import compare
from abicheck.compare.header_overloads import is_header_pattern
from abicheck.compare.member_types import MemberTypes
from abicheck.compare.record_layout import record_layout_index
from abicheck.diff_filtering import _filter_reserved_field_renames
from abicheck.diff_types import _diff_type_fields, _diff_type_pair
from abicheck.elf_metadata import ElfMetadata, ElfSymbol, SymbolBinding, SymbolType
from abicheck.extract.semantic_normalizer import normalize_header_ast
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from abicheck.model.identity import entity_id_for_function, entity_id_for_type
from abicheck.model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX

# -- restated findings about a member whose bytes stayed in place

_RECORD_ID = entity_id_for_type((), "R")


def _member(kind: ChangeKind, member: str, record: str = "R") -> Change:
    return Change(kind=kind, symbol=f"{record}::{member}", description="member")


def _verified(
    kind: ChangeKind = ChangeKind.FIELD_RENAMED,
    *,
    old: str | None = "reserved",
    new: str | None = "flags",
    entity: bool = True,
    qualified: str | None = None,
) -> Change:
    return Change(
        kind=kind,
        symbol="R",
        description="rename",
        old_value=old,
        new_value=new,
        qualified_name=qualified,
        entity_id=_RECORD_ID if entity else None,
    )


@pytest.mark.parametrize(
    "restated",
    [
        _member(ChangeKind.STRUCT_FIELD_REMOVED, "reserved"),
        _member(ChangeKind.STRUCT_FIELD_OFFSET_CHANGED, "reserved"),
        _member(ChangeKind.TYPE_FIELD_ADDED, "flags"),
    ],
    ids=lambda c: c.kind.value,
)
@pytest.mark.parametrize(
    "kind", [ChangeKind.FIELD_RENAMED, ChangeKind.USED_RESERVED_FIELD]
)
def test_a_verified_rename_absorbs_its_restatements(kind, restated) -> None:
    rename = _verified(kind)
    assert _filter_reserved_field_renames([restated, rename]) == [rename]


def test_only_a_verified_rename_absorbs_anything() -> None:
    removed = _member(ChangeKind.STRUCT_FIELD_REMOVED, "reserved")
    unverified = _verified(entity=False)
    assert _filter_reserved_field_renames([unverified, removed]) == [
        unverified,
        removed,
    ]
    # An identified finding of another kind names old and new values as well.
    retyped = _verified(ChangeKind.TYPE_FIELD_TYPE_CHANGED)
    assert _filter_reserved_field_renames([retyped, removed]) == [retyped, removed]


def test_an_unverified_finding_does_not_hide_a_later_rename() -> None:
    other = _verified(ChangeKind.TYPE_SIZE_CHANGED, old="32", new="64")
    removed = _member(ChangeKind.STRUCT_FIELD_REMOVED, "reserved")
    rename = _verified()
    assert _filter_reserved_field_renames([other, removed, rename]) == [other, rename]


def test_restatements_are_found_under_the_qualified_record_name() -> None:
    rename = _verified(qualified="ns::R")
    removed = _member(ChangeKind.STRUCT_FIELD_REMOVED, "reserved", "ns::R")
    assert _filter_reserved_field_renames([removed, rename]) == [rename]


@pytest.mark.parametrize(
    ("rename", "restated"),
    [
        (_verified(new=None), _member(ChangeKind.STRUCT_FIELD_REMOVED, "reserved")),
        (_verified(old=None), _member(ChangeKind.TYPE_FIELD_ADDED, "flags")),
    ],
    ids=["old-name-only", "new-name-only"],
)
def test_one_known_name_is_enough(rename, restated) -> None:
    assert _filter_reserved_field_renames([restated, rename]) == [rename]


# -- function pairs


def _fn(name: str = "m", *, ident: bool = True, **facts) -> Function:
    mangled = facts.pop("mangled", f"_Z1{name}i")
    identity = entity_id_for_function((), name, mangled_name=mangled)
    # Said outright: an omitted value is not established and not compared.
    facts = {"is_inline": False, "is_deleted": False, **facts}
    return Function(
        name=name,
        mangled=mangled,
        return_type="void",
        params=facts.pop("params", [Param(name="a", type="int")]),
        visibility=facts.pop("visibility", Visibility.PUBLIC),
        **{"entity_id": identity if ident else None, **facts},
    )


def _exports(*names: str) -> ElfMetadata:
    return ElfMetadata(
        symbols=[
            ElfSymbol(name=n, binding=SymbolBinding.GLOBAL, sym_type=SymbolType.FUNC)
            for n in names
        ]
    )


def _snap(*functions: Function, ir: bool = False, **facts) -> AbiSnapshot:
    semantic = (
        normalize_header_ast(
            types=[],
            enums=[],
            typedefs_qualified={},
            typedef_entity_ids={},
            producer="castxml",
            functions=list(functions),
        )
        if ir
        else None
    )
    return AbiSnapshot(
        library="l",
        version="1",
        functions=list(functions),
        semantic_ir=semantic,
        from_headers=True,
        **facts,
    )


_Detector = Callable[
    [dict[str, Function], dict[str, Function], AbiSnapshot, AbiSnapshot], object
]
_DETECTORS: dict[str, _Detector] = {
    "inline": lambda om, nm, o, n: diff_symbols._check_inline_transitions(om, nm, o, n),
    "access": lambda om, nm, o, n: diff_symbols._check_method_access_changes(
        om, nm, o, n
    ),
    "parameters": lambda om, nm, o, n: list(
        diff_symbols._parameter_view_pairs(o, n, om, nm)
    ),
    "deleted": lambda om, nm, o, n: diff_symbols._detect_newly_deleted_functions(
        om, nm, o, n
    ),
}


def _by_key(snap: AbiSnapshot) -> dict[str, Function]:
    return {f.mangled: f for f in snap.declarations.functions}


@pytest.mark.parametrize("detector", _DETECTORS)
def test_each_side_is_read_through_its_own_semantic_ir(detector, monkeypatch) -> None:
    """ADR-063 6B: a detector reads the facts of a side from that side's IR."""
    old, new = _snap(_fn(), ir=True), _snap(_fn("m", is_inline=True), ir=True)
    assert old.canonical_ir is not None and new.canonical_ir is not None
    read: list[object] = []
    index = diff_symbols.function_signature_index

    def recording(ir, functions, **kwargs):
        read.append(ir)
        return index(ir, functions, **kwargs)

    monkeypatch.setattr(diff_symbols, "function_signature_index", recording)
    _DETECTORS[detector](_by_key(old), _by_key(new), old, new)
    assert read[0] is old.canonical_ir and read[1] is new.canonical_ir
    # The deletion detector also reads the re-keyed old constructors.
    assert all(ir is old.canonical_ir for ir in read[2:])


def test_access_changes_are_found_without_snapshots() -> None:
    old = {"_Z1mi": _fn()}
    new = {"_Z1mi": _fn(access=AccessLevel.PRIVATE)}
    (change,) = diff_symbols._check_method_access_changes(old, new)
    assert change.kind is ChangeKind.METHOD_ACCESS_CHANGED
    assert "m" in change.description and "None" not in change.description


def test_every_changed_pair_is_reported() -> None:
    old = _snap(_fn("p"), _fn("q"))
    hidden = _snap(
        _fn("p", access=AccessLevel.PRIVATE), _fn("q", access=AccessLevel.PROTECTED)
    )
    found = diff_symbols._check_method_access_changes(
        _by_key(old), _by_key(hidden), old, hidden
    )
    assert [c.symbol for c in found] == ["_Z1pi", "_Z1qi"]
    inline = _snap(_fn("p", is_inline=True), _fn("q", is_inline=True))
    found = diff_symbols._check_inline_transitions(
        _by_key(old), _by_key(inline), old, inline
    )
    assert [c.symbol for c in found] == ["_Z1pi", "_Z1qi"]


@pytest.mark.parametrize("stale", ["old", "new"])
def test_a_stale_inline_fact_on_either_side_is_not_compared(stale) -> None:
    sides = {
        side: _snap(
            _fn(is_inline=side == "new"),
            stale_fact_families=frozenset({"inline"} if side == stale else ()),
        )
        for side in ("old", "new")
    }
    old, new = sides["old"], sides["new"]
    assert not diff_symbols._check_inline_transitions(
        _by_key(old), _by_key(new), old, new
    )


@pytest.mark.parametrize(
    ("elf", "says"),
    [
        (_exports("_Z1mi"), "symbol still exported: m"),
        (_exports("other"), "no longer exported: m"),
        (None, "no export table was read"),
    ],
    ids=["exported", "gone", "no-table"],
)
@pytest.mark.parametrize("identified", ["old", "new"])
def test_becoming_inline_says_what_the_export_table_shows(
    elf, says, identified
) -> None:
    old = _snap(_fn(ident=identified == "old"), elf=_exports("_Z1mi"))
    new = _snap(_fn(ident=identified == "new", is_inline=True), elf=elf)
    (change,) = diff_symbols._check_inline_transitions(
        _by_key(old), _by_key(new), old, new
    )
    assert change.kind is ChangeKind.FUNC_BECAME_INLINE
    assert says in change.description
    # Either side's identity is enough.
    assert change.entity_id == entity_id_for_function((), "m", mangled_name="_Z1mi")


def test_losing_inline_names_the_function() -> None:
    old, new = _snap(_fn(is_inline=True)), _snap(_fn())
    (change,) = diff_symbols._check_inline_transitions(
        _by_key(old), _by_key(new), old, new
    )
    assert change.kind is ChangeKind.FUNC_LOST_INLINE
    assert "m" in change.description and "None" not in change.description


# A constructor has no linker name in CastXML output: its key holds the written
# parameter types, so ``W(int)`` and ``W(Ms)`` with ``typedef int Ms`` differ.
def _constructor(written: str, **facts) -> Function:
    return _fn(
        "W",
        mangled=f"{SYNTHETIC_CTOR_KEY_PREFIX}W({written})",
        params=[Param(name="a", type=written)],
        **facts,
    )


def _respelled(**facts) -> tuple[AbiSnapshot, AbiSnapshot]:
    record = RecordType(name="W", kind="class")
    return (
        _snap(_constructor("int"), types=[record]),
        _snap(
            _constructor("Ms", **facts),
            types=[record],
            typedefs={"Ms": "int"},
            typedefs_qualified={"Ms": "int"},
        ),
    )


@pytest.mark.parametrize(
    ("detector", "facts", "kind"),
    [
        ("inline", {"is_inline": True}, ChangeKind.FUNC_BECAME_INLINE),
        (
            "access",
            {"access": AccessLevel.PRIVATE},
            ChangeKind.METHOD_ACCESS_CHANGED,
        ),
        ("deleted", {"is_deleted": True}, ChangeKind.FUNC_DELETED),
    ],
)
def test_a_respelled_constructor_is_still_one_pair(detector, facts, kind) -> None:
    old, new = _respelled(**facts)
    (change,) = _DETECTORS[detector](_by_key(old), _by_key(new), old, new)
    assert (change.kind, change.symbol) == (kind, f"{SYNTHETIC_CTOR_KEY_PREFIX}W(Ms)")


def test_a_respelled_constructor_keeps_its_parameters_paired() -> None:
    old, new = _respelled()
    ((key, before, after, _, _),) = diff_symbols._parameter_view_pairs(
        old, new, _by_key(old), _by_key(new)
    )
    assert (key, before.params[0].type, after.params[0].type) == (
        f"{SYNTHETIC_CTOR_KEY_PREFIX}W(Ms)",
        "int",
        "Ms",
    )


# -- deleted functions


def _deleted(name: str, **facts) -> Function:
    return _fn(name, is_deleted=True, **facts)


def _newly_deleted(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    return [
        c.symbol
        for c in diff_symbols._detect_newly_deleted_functions(
            _by_key(old), _by_key(new), old, new
        )
    ]


@pytest.mark.parametrize(
    ("before", "after", "reported"),
    [
        ((), (), False),
        (("_Z1mi",), (), True),
        ((), ("_Z1mi",), True),
        (("_Z1mi",), ("_Z1mi",), True),
    ],
)
def test_a_debug_only_deletion_needs_an_export_on_one_side(
    before, after, reported
) -> None:
    old = _snap(_fn(), elf=_exports("other", *before))
    new = _snap(_deleted("m", deleted_from_dwarf=True), elf=_exports("other", *after))
    assert _newly_deleted(old, new) == (["_Z1mi"] if reported else [])


@pytest.mark.parametrize("read", ["old", "new", "neither"])
def test_an_unread_export_table_does_not_hide_a_deletion(read) -> None:
    elf = _exports("other")
    old = _snap(_fn(), elf=elf if read == "old" else None)
    new = _snap(
        _deleted("m", deleted_from_dwarf=True), elf=elf if read == "new" else None
    )
    assert _newly_deleted(old, new) == ["_Z1mi"]


@pytest.mark.parametrize("identified", ["old", "new"])
@pytest.mark.parametrize(
    ("detector", "facts"),
    [("deleted", {"is_deleted": True}), ("access", {"access": AccessLevel.PRIVATE})],
)
def test_a_finding_names_and_identifies_its_function(
    detector, facts, identified
) -> None:
    old = _snap(_fn(ident=identified == "old"))
    new = _snap(_fn(ident=identified == "new", **facts))
    (change,) = _DETECTORS[detector](_by_key(old), _by_key(new), old, new)
    assert change.entity_id == entity_id_for_function((), "m", mangled_name="_Z1mi")
    assert re.search(r"\bm\b", change.description)


def test_a_skipped_function_does_not_end_the_search() -> None:
    """An internal, a header-pattern and a hidden deletion come first."""
    exports = _exports("_Z1zi")
    # A function template only the headers hold: no linker name and no export.
    pattern = {
        "mangled": "p",
        "entity_id": entity_id_for_function((), "p", param_types=("int",)),
        "in_public_contract_fact": Fact.present(True, producer="clang"),
        "binary_exported_fact": Fact.present(False, producer="clang"),
    }
    assert is_header_pattern(_fn("p", **pattern))
    hidden = {"visibility": Visibility.HIDDEN}
    old = _snap(
        _fn("i"), _fn("p", **pattern), _fn("h", **hidden), _fn("z"), elf=exports
    )
    new = _snap(
        _deleted("i", deleted_from_dwarf=True),
        _deleted("p", **pattern),
        _deleted("h", **hidden),
        _deleted("z"),
        elf=exports,
    )
    assert _newly_deleted(old, new) == ["_Z1zi"]


# -- record members


def _record(*fields: tuple[str, str], **facts) -> RecordType:
    return RecordType(
        name="R",
        kind="struct",
        size_bits=32,
        fields=[TypeField(name=n, type=t, offset_bits=0) for n, t in fields],
        **facts,
    )


def _different(*_: object) -> bool:
    return False


@pytest.mark.parametrize(
    ("old", "new"), [("T", "T"), ("struct T", "T"), ("const char *", "char *")]
)
def test_a_member_of_another_type_with_the_same_spelling_is_removed(old, new) -> None:
    """Without the proof that both members have one type, the edit is no rename.
    Equal or cv-different spellings are no retype either: the member is gone."""
    changes = _diff_type_fields(
        "R", _record(("a", old)), _record(("b", new)), same_type=_different
    )
    kinds = {c.kind for c in changes}
    assert ChangeKind.TYPE_FIELD_REMOVED in kinds
    assert not kinds & {ChangeKind.FIELD_RENAMED, ChangeKind.TYPE_FIELD_TYPE_CHANGED}


class _NoProof(MemberTypes):
    def within(self, before, after):
        return _different


def test_the_record_comparison_uses_the_member_type_proof() -> None:
    old, new = _record(("a", "T")), _record(("b", "T"))
    sides = _snap(types=[old]), _snap(types=[new])

    def kinds(proof: type[MemberTypes]) -> set[ChangeKind]:
        changes = _diff_type_pair(
            "R",
            old,
            new,
            {},
            {},
            {"R": old},
            {"R": new},
            castxml_backed=True,
            vtable_facts_reliable=True,
            layout_indexes=tuple(
                record_layout_index(None, side.declarations.types, None, ())
                for side in sides
            ),
            member_types=proof(*sides),
        )
        return {c.kind for c in changes}

    assert ChangeKind.TYPE_FIELD_REMOVED not in kinds(MemberTypes)
    assert ChangeKind.TYPE_FIELD_REMOVED in kinds(_NoProof)


def test_a_dropped_override_reads_the_old_bases() -> None:
    """``D`` stops overriding ``B::f``: its slot goes back to the base's."""

    def method(owner: str) -> Function:
        return _fn(
            f"{owner}::f",
            mangled=f"_ZN1{owner}1fEv",
            params=[],
            is_virtual=True,
        )

    base = RecordType(name="B", kind="class", size_bits=64, vtable=["_ZN1B1fEv"])

    def derived(slot: str) -> RecordType:
        return RecordType(
            name="D", kind="class", size_bits=64, bases=["B"], vtable=[slot]
        )

    old = _snap(method("B"), method("D"), types=[base, derived("_ZN1D1fEv")])
    new = _snap(method("B"), types=[base, derived("_ZN1B1fEv")])
    kinds = {c.kind for c in compare(old, new).changes}
    assert ChangeKind.TYPE_VTABLE_CHANGED not in kinds
    assert ChangeKind.FUNC_REMOVED in kinds
