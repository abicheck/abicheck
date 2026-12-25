# SPDX-License-Identifier: Apache-2.0
"""Scopes, friends and re-exported names over hand-written declarations.

``tests/test_api_names_integration.py`` measures the same rules with real
clients; here each rule stands next to the twin that has to stay quiet.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.compare.inline_namespace_move import inline_namespace_moves
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import (
    AbiSnapshot,
    Function,
    RecordType,
    TypeField,
    Visibility,
    source_name_table as keys,
)
from tests.unit.compare.test_source_names import fn, found, member, snap

ATTRIBUTES = "format,malloc,pure"
MARK = {keys.SCOPES_MODELLED: ATTRIBUTES, "x": ""}


def record(name: str, *fields: TypeField, **extra: Any) -> RecordType:
    return RecordType(
        name=name.rpartition("::")[2],
        qualified_name=name,
        kind="struct",
        fields=list(fields),
        **extra,
    )


# -- friends a caller can define -------------------------------------------------

_FRIEND = {f"{keys.FRIEND_CLASS}n::C n::Probe": ""}


@pytest.mark.parametrize(
    ("row", "new_types", "exports", "marked", "expected"),
    [
        (_FRIEND, ["n::C"], [], True, [("class_template_friend_removed", "n::C")]),
        # The library's own class: defined by a header, or by its exports.
        ({k: "defined" for k in _FRIEND}, ["n::C"], [], True, []),
        (_FRIEND, ["n::C", "n::Probe"], [], True, []),
        (_FRIEND, ["n::C"], ["_ZN1n5Probe3runEv"], True, []),
        # The class went away as a whole, or an old table cannot tell.
        (_FRIEND, [], [], True, []),
        (_FRIEND, ["n::C"], [], False, []),
    ],
)
def test_a_withdrawn_friendship(
    row: dict[str, str],
    new_types: list[str],
    exports: list[str],
    marked: bool,
    expected: list[tuple[str, str]],
) -> None:
    mark = MARK if marked else {"x": ""}
    old = snap(
        {**mark, **row},
        types=[record("n::C")],
        elf=ElfMetadata(symbols=[ElfSymbol(name=s) for s in exports]),
    )
    new = snap(mark, types=[record(n) for n in new_types])
    assert found(old, new) == expected


# -- an inline namespace that is none any more -----------------------------------


@pytest.mark.parametrize(
    ("new_rows", "still_there", "expected"),
    [
        ({}, True, [("using_declaration_removed", "n")]),
        # Still offered: the directive, or a using-declaration of the name.
        ({f"{keys.USING_DIRECTIVE}n v1": ""}, True, []),
        ({f"{keys.USING}n::f": [member("n::v1", "f")]}, True, []),
        ({f"{keys.INLINE_NAMESPACE}n::v1": ""}, True, []),
        # The function itself went: its own removal says so.
        ({}, False, []),
    ],
)
def test_a_namespace_that_lost_inline(
    new_rows: dict[str, Any], still_there: bool, expected: list[tuple[str, str]]
) -> None:
    functions = [fn("n::v1::f", "_ZN1n2v11fEi")]
    old = snap({**MARK, f"{keys.INLINE_NAMESPACE}n::v1": ""}, functions=functions)
    new = snap({**MARK, **new_rows}, functions=functions if still_there else [])
    lost = [c for c in found(old, new) if c[0] == "using_declaration_removed"]
    assert lost == expected


@pytest.mark.parametrize(
    ("old_name", "new_name", "old_inline", "new_inline", "moved"),
    [
        (("n::f", "_ZN1n1fEv"), ("n::a::f", "_ZN1n1a1fEv"), "", "n::a", True),
        (("n::a::f", "_ZN1n1a1fEv"), ("n::f", "_ZN1n1fEv"), "n::a", "", True),
        (("n::a::f", "_ZN1n1a1fEv"), ("n::b::f", "_ZN1n1b1fEv"), "n::a", "n::b", True),
        # An ordinary namespace is part of what the caller writes.
        (("n::f", "_ZN1n1fEv"), ("n::a::f", "_ZN1n1a1fEv"), "", "", False),
        (("n::a::f", "_ZN1n1a1fEv"), ("n::b::f", "_ZN1n1b1fEv"), "n::a", "", False),
        # Another function, or other parameters.
        (("n::f", "_ZN1n1fEv"), ("n::a::g", "_ZN1n1a1gEv"), "", "n::a", False),
        (("n::f", "_ZN1n1fEv"), ("n::a::f", "_ZN1n1a1fEi"), "", "n::a", False),
    ],
)
def test_one_symbol_is_enough_where_the_header_says_inline(
    old_name: tuple[str, str],
    new_name: tuple[str, str],
    old_inline: str,
    new_inline: str,
    moved: bool,
) -> None:
    def side(name: tuple[str, str], inline: str) -> AbiSnapshot:
        rows = {f"{keys.INLINE_NAMESPACE}{inline}": ""} if inline else {}
        return snap({**MARK, **rows}, functions=[fn(*name)])

    changes = inline_namespace_moves(
        side(old_name, old_inline), side(new_name, new_inline)
    )
    assert [c.kind.value for c in changes] == (
        ["inline_namespace_moved"] if moved else []
    )


@pytest.mark.parametrize(
    ("kept", "reported"), [((), True), (("v1",), False), (("v1", "v0"), False)]
)
def test_a_version_added_beside_the_old_ones(
    kept: tuple[str, ...], reported: bool
) -> None:
    def side(versions: tuple[str, ...]) -> AbiSnapshot:
        return snap(
            MARK,
            functions=[fn(f"n::{v}::f", f"_ZN1n2{v}1fEv") for v in versions],
        )

    old = side(kept or ("v1",))
    kinds = {c.kind.value for c in compare(old, side((*kept, "v2"))).changes}
    assert ("inline_namespace_version_bumped" in kinds) is reported, kinds


# -- attributes: only what both tables would have recorded -------------------------


@pytest.mark.parametrize(
    ("old_mark", "attribute", "expected"),
    [
        (MARK, "format", ["func_contract_attribute_added"]),
        (MARK, "pure", ["func_contract_attribute_added"]),
        # A table without the marker knows ``pure`` and not ``format``.
        ({"x": ""}, "pure", ["func_contract_attribute_added"]),
        ({"x": ""}, "format", []),
    ],
)
def test_an_attribute_an_older_table_did_not_know(
    old_mark: dict[str, str], attribute: str, expected: list[str]
) -> None:
    functions = [fn("f", "f")]
    new = {**MARK, f"{keys.ATTRIBUTES}f": attribute}
    got = found(snap(old_mark, functions=functions), snap(new, functions=functions))
    assert [kind for kind, _ in got] == expected


# -- a type under its old name ------------------------------------------------------


def _alias(rows: dict[str, Any], **typedefs: str) -> dict[str, Any]:
    return {
        "table": {**MARK, **rows},
        "typedefs_qualified": {k.replace("__", "::"): v for k, v in typedefs.items()},
    }


@pytest.mark.parametrize(
    ("left_behind", "removed"),
    [
        (_alias({f"{keys.USING}a::S": [["type", "b", "S", "", "", "public"]]}), False),
        (_alias({}, a__S="b::S"), False),
        (_alias({}, a__S="S"), False),
        (_alias({}), True),
        (_alias({f"{keys.USING}a::S": [["type", "c", "S", "", "", "public"]]}), True),
    ],
)
@pytest.mark.parametrize("grown", [False, True])
def test_a_type_that_moved_and_left_its_name(
    left_behind: dict[str, Any], removed: bool, grown: bool
) -> None:
    fields = [TypeField(name="x", type="int", offset_bits=0)]
    extra = [TypeField(name="y", type="int", offset_bits=32)] if grown else []
    old = snap(MARK, types=[record("a::S", *fields, size_bits=32)])
    new = snap(
        left_behind["table"],
        types=[record("b::S", *fields, *extra, size_bits=64 if grown else 32)],
        typedefs_qualified=left_behind["typedefs_qualified"],
    )
    kinds = {c.kind.value for c in compare(old, new).changes}
    assert ("type_removed" in kinds) is removed, kinds
    # Its layout is still compared under the name the callers use.
    assert ("type_size_changed" in kinds) is (grown and not removed), kinds


# -- volatile binds in C and not in C++ ---------------------------------------------


@pytest.mark.parametrize(
    ("profile", "symbol", "verdict"),
    [
        ("cpp", "f", "API_BREAK"),
        ("sycl", "f", "API_BREAK"),
        ("c", "f", "COMPATIBLE_WITH_RISK"),
        (None, "_Z1fv", "API_BREAK"),
        (None, "f", "COMPATIBLE_WITH_RISK"),
    ],
)
def test_a_field_that_became_volatile(
    profile: str | None, symbol: str, verdict: str
) -> None:
    def side(is_volatile: bool) -> AbiSnapshot:
        return AbiSnapshot(
            library="lib.so",
            version="1",
            from_headers=True,
            ast_producer="castxml",
            language_profile=profile,
            functions=[
                Function(
                    name="f",
                    mangled=symbol,
                    return_type="S*",
                    visibility=Visibility.PUBLIC,
                )
            ],
            types=[
                record(
                    "S",
                    TypeField(
                        name="v", type="int", offset_bits=0, is_volatile=is_volatile
                    ),
                    size_bits=32,
                )
            ],
        )

    result = compare(side(False), side(True))
    kinds = {c.kind.value for c in result.changes}
    assert "field_became_volatile" in kinds
    assert result.verdict.value == verdict


# -- a hidden friend that is still declared -----------------------------------------


@pytest.mark.parametrize(
    "befriend", [lambda f: f, lambda f: None], ids=["declared", "gone"]
)
def test_a_friend_that_became_an_ordinary_function(
    befriend: Callable[[Function], Function | None],
) -> None:
    def friend(hidden: bool) -> Function:
        return fn(
            "operator==",
            "_ZeqRK1SS1_",
            is_inline=True,
            is_hidden_friend=hidden,
            hidden_friend_owner="S" if hidden else None,
        )

    def side(function: Function | None) -> AbiSnapshot:
        return AbiSnapshot(
            library="lib.so",
            version="1",
            from_headers=True,
            ast_producer="castxml",
            functions=[function] if function else [],
            types=[record("S")],
        )

    result = compare(side(friend(True)), side(befriend(friend(False))))
    quiet = result.verdict.value in ("NO_CHANGE", "COMPATIBLE")
    assert quiet is (befriend(friend(False)) is not None), result.changes
