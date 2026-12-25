"""A function whose symbol changed still reports its other changes.

A mangled name holds scope, parameters and qualifiers. Every detector of what it
does not hold joins the two releases by symbol, so an edit of the result beside
an edit of a parameter was in no finding: the report showed one function gone
and one added. The generated pairs of ``abiforge.model.pairs`` found it on 12 of
the first 1300 releases with two edits.

The invariant: whatever changes the symbol, an edit the symbol does not show is
reported with the kind it has when the symbol stays.
"""

from __future__ import annotations

import pytest

from abicheck.checker import Verdict, compare
from abicheck.compare.replaced_declaration import replaced_declarations
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    Function,
    Param,
    RecordType,
    TypeField,
)
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import replace_with_fact_sync

OLD = "_ZN1C3runEii"
BASE = Function(
    name="C::run",
    mangled=OLD,
    return_type="int",
    params=[Param(name="a", type="int"), Param(name="b", type="int", default="4")],
    is_noexcept=False,
    is_inline=False,
)
_LONG = [Param(name="a", type="long"), Param(name="b", type="int", default="4")]
_MORE = [
    Param(name="a", type="int"),
    Param(name="x", type="int"),
    Param(name="b", type="int", default="4"),
]
#: Edits the symbol shows: the new symbol, and what else they set.
MANGLED: dict[str, tuple[str, dict[str, object]]] = {
    "retyped": ("_ZN1C3runEli", {"params": _LONG}),
    "added": ("_ZN1C3runEiii", {"params": _MORE}),
    "removed": ("_ZN1C3runEi", {"params": BASE.params[1:]}),
    "const": ("_ZNK1C3runEii", {"is_const": True}),
}
#: Edits it does not show, with the finding each owes.
UNMANGLED: dict[str, tuple[dict[str, object], ChangeKind]] = {
    "result": ({"return_type": "double"}, ChangeKind.FUNC_RETURN_CHANGED),
    "access": ({"access": AccessLevel.PRIVATE}, ChangeKind.METHOD_ACCESS_CHANGED),
    "noexcept": ({"is_noexcept": True}, ChangeKind.FUNC_NOEXCEPT_ADDED),
    "inline": ({"is_inline": True}, ChangeKind.FUNC_BECAME_INLINE),
    "deleted": ({"is_deleted": True}, ChangeKind.FUNC_DELETED),
}


def _snapshot(*functions: Function, exported: bool = True) -> AbiSnapshot:
    names = [f.mangled for f in functions] if exported else ["_Z5otherv"]
    return AbiSnapshot(
        library="lib",
        version="1",
        functions=list(functions),
        elf=ElfMetadata(symbols=[ElfSymbol(name=n) for n in names]),
        platform="elf",
        from_headers=True,
        ast_producer="castxml",
    )


def _kinds(old: AbiSnapshot, new: AbiSnapshot) -> list[ChangeKind]:
    changes = replaced_declarations(old, new)
    assert all(c.symbol == OLD for c in changes)
    return [c.kind for c in changes]


@pytest.mark.parametrize("shown", MANGLED)
@pytest.mark.parametrize("silent", UNMANGLED)
def test_an_edit_the_symbol_does_not_show_is_reported(shown: str, silent: str) -> None:
    symbol, fields = MANGLED[shown]
    more, kind = UNMANGLED[silent]
    new = replace_with_fact_sync(BASE, mangled=symbol, **fields, **more)
    assert _kinds(_snapshot(BASE), _snapshot(new)) == [kind]


@pytest.mark.parametrize("shown", MANGLED)
def test_the_symbol_alone_adds_no_finding(shown: str) -> None:
    symbol, fields = MANGLED[shown]
    new = replace_with_fact_sync(BASE, mangled=symbol, **fields)
    assert _kinds(_snapshot(BASE), _snapshot(new)) == []


@pytest.mark.parametrize(
    ("default", "kind"),
    [
        (None, ChangeKind.PARAM_DEFAULT_VALUE_REMOVED),
        ("9", ChangeKind.PARAM_DEFAULT_VALUE_CHANGED),
    ],
)
def test_a_default_is_followed_past_an_added_parameter(
    default: str | None, kind: ChangeKind
) -> None:
    """``b`` moves from second to third place; ``x`` took its place and type."""
    params = [*_MORE[:2], Param(name="b", type="int", default=default)]
    new = replace_with_fact_sync(BASE, mangled="_ZN1C3runEiii", params=params)
    assert _kinds(_snapshot(BASE), _snapshot(new)) == [kind]


def test_two_overloads_that_came_and_went_are_not_one_function() -> None:
    kept = replace_with_fact_sync(BASE, mangled="_ZN1C3runEv", params=[])
    new = Function(
        name="C::run",
        mangled="_ZN1C3runEPKcS1_S1_",
        return_type="double",
        params=[Param(name=n, type="const char *") for n in "xyz"],
    )
    assert _kinds(_snapshot(BASE, kept), _snapshot(new, kept)) == []


def test_two_candidates_make_no_pair() -> None:
    news = [
        replace_with_fact_sync(
            BASE, mangled=symbol, return_type="double", params=params
        )
        for symbol, params in (
            ("_ZN1C3runEli", _LONG),
            ("_ZN1C3runEiii", _MORE),
        )
    ]
    assert _kinds(_snapshot(BASE), _snapshot(*news)) == []


def test_a_function_the_library_did_not_export_was_not_replaced() -> None:
    """Nothing broke in the binary, so a break of the result is no fact of it."""
    new = replace_with_fact_sync(
        BASE, mangled="_ZN1C3runEli", params=_LONG, return_type="double"
    )
    assert _kinds(_snapshot(BASE, exported=False), _snapshot(new)) == []


def test_without_headers_no_pair_is_claimed() -> None:
    new = replace_with_fact_sync(
        BASE, mangled="_ZN1C3runEli", params=_LONG, return_type="double"
    )
    old, bare = _snapshot(BASE), _snapshot(new)
    bare.from_headers = False
    assert _kinds(old, bare) == []


@pytest.mark.known_gap_canary
def test_a_member_in_the_place_of_another_reads_as_a_rename() -> None:
    """``int id`` goes and an unrelated ``int fresh`` takes its bytes: a break for
    a program built before, which the headers cannot tell from a rename."""

    def record(first: str) -> AbiSnapshot:
        fields = [
            TypeField(name=first, type="int", offset_bits=0),
            TypeField(name="last", type="int", offset_bits=32),
        ]
        taker = Function(
            name="take",
            mangled="_Z4take1R",
            return_type="int",
            params=[Param(name="r", type="R")],
        )
        side = _snapshot(taker)
        side.declarations.types = [
            RecordType(
                name="R", kind="struct", size_bits=64, alignment_bits=32, fields=fields
            )
        ]
        return side

    result = compare(record("id"), record("fresh"))
    assert [c.kind for c in result.changes] == [ChangeKind.FIELD_RENAMED]
    assert result.verdict is not Verdict.BREAKING
