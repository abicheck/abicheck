# SPDX-License-Identifier: Apache-2.0
"""A special member is lost when the class stops offering the operation.

Bug class ``compare.implicit_member_semantics``: whether the header spells a
member, or the translation unit happens to use it, decides nothing. The rows of
``_CASES`` are the language rule written by hand; the snapshots carry what the
two header backends record for it.
"""

from __future__ import annotations

import itertools
import json

import pytest

from abicheck.checker import compare
from abicheck.compare.implicit_member_offers import declared_node_ids
from abicheck.compare.implicit_member_surface import drop_replaced_implicit_members
from abicheck.elf_metadata import ElfMetadata, ElfSymbol, SymbolBinding
from abicheck.extract.headers.clang.special_members import special_members
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.declarations import Function, Param, Visibility
from abicheck.model.identity import Namespace, entity_id_for_type
from abicheck.model.source_graph import GraphNode, SourceGraphSummary
from abicheck.model.source_name_table import SPECIAL_MEMBERS
from abicheck.model.synthetic_key import SYNTHETIC_CTOR_KEY_PREFIX
from abicheck.policy.classification import Verdict

_REMOVED = {
    ChangeKind.FUNC_REMOVED,
    ChangeKind.INLINE_FUNCTION_REMOVED,
    ChangeKind.FUNC_VISIBILITY_CHANGED,
}

#: row name -> (mangled, name, parameter type)
_OPERATIONS = {
    "default": ("_ZN1BC1Ev", "B", None),
    "copy": ("_ZN1BC1ERKS_", "B", "const B &"),
    "move": ("_ZN1BC1EOS_", "B", "B &&"),
    "copy-assign": ("_ZN1BaSERKS_", "operator=", "const B &"),
    "move-assign": ("_ZN1BaSEOS_", "operator=", "B &&"),
    "destroy": ("_ZN1BD1Ev", "~B", None),
}


def _member(operation: str, exported: bool | None) -> Function:
    mangled, name, parameter = _OPERATIONS[operation]
    return Function(
        name=name,
        mangled=mangled,
        return_type="void",
        params=[Param(name="o", type=parameter)] if parameter else [],
        visibility=Visibility.PUBLIC if exported else Visibility.HIDDEN,
        is_inline=True,
        declared_in_headers_fact=Fact.present(True, producer="clang"),
        in_public_contract_fact=Fact.present(True, "public header"),
        binary_exported_fact=(
            Fact.not_collected("no table")
            if exported is None
            else Fact.present(exported, producer="elf")
        ),
    )


def _clang_side(
    row: dict[str, str],
    members: list[Function],
    exports: tuple[str, ...] = (),
    field_type: str = "int",
) -> AbiSnapshot:
    anchor = Function(
        name="anchor", mangled="anchor", return_type="int", is_extern_c=True
    )
    anchor.visibility = Visibility.PUBLIC
    names = ("anchor", *exports)
    return AbiSnapshot(
        library="libb.so",
        version="1",
        functions=[anchor, *members],
        types=[
            RecordType(
                name="B",
                kind="struct",
                size_bits=32,
                fields=[TypeField(name="a", type=field_type, offset_bits=0)],
            )
        ],
        elf=ElfMetadata(
            symbols=[ElfSymbol(name=n, binding=SymbolBinding.WEAK) for n in names]
        ),
        from_headers=True,
        cxx_source_names={SPECIAL_MEMBERS + "B": json.dumps(row)},
    )


def _removals(old: AbiSnapshot, new: AbiSnapshot) -> set[str]:
    return {c.symbol for c in compare(old, new).changes if c.kind in _REMOVED}


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("now", ["implicit", "declared", "defaulted", "unknown", None])
@pytest.mark.parametrize(
    ("was_exported", "still_exported"),
    [(False, False), (True, True), (True, False)],
    ids=["never", "kept", "lost"],
)
@pytest.mark.parametrize("stamped", [True, False], ids=["stamped", "table-only"])
def test_a_spelled_member_is_removed_only_with_its_operation_or_its_symbol(
    operation: str,
    now: str | None,
    was_exported: bool,
    still_exported: bool,
    stamped: bool,
) -> None:
    """*stamped*: the declaration says itself whether it is exported (the hybrid
    front end leaves that to the export table)."""
    symbol = _OPERATIONS[operation][0]
    old = _clang_side(
        {operation: "declared"},
        [_member(operation, was_exported if stamped else None)],
        (symbol,) if was_exported else (),
    )
    new = _clang_side(
        {} if now is None else {operation: now},
        [],
        (symbol,) if still_exported else (),
    )
    offered = now in {"implicit", "declared", "defaulted"}
    binds = not was_exported or still_exported
    assert (symbol in _removals(old, new)) is not (offered and binds)


@pytest.mark.parametrize("field_type", ["int", "long"])
@pytest.mark.parametrize("was", ["defaulted", "declared"])
def test_an_undecided_constructor_is_judged_by_unchanged_parts(
    was: str, field_type: str
) -> None:
    """``S() = default`` was usable, so the same parts give a usable implicit
    one. A constructor with a body, or a changed field, decides nothing."""
    old = _clang_side({"default": was}, [_member("default", False)])
    new = _clang_side({"default": "unknown"}, [], field_type=field_type)
    kept = was == "defaulted" and field_type == "int"
    assert (not _removals(old, new)) is kept


def test_no_row_for_the_class_keeps_the_removal() -> None:
    old = _clang_side({"destroy": "declared"}, [_member("destroy", False)])
    new = _clang_side({}, [])
    new.cxx_source_names = {SPECIAL_MEMBERS + "Other": '{"destroy": "implicit"}'}
    assert _removals(old, new) == {"_ZN1BD1Ev"}


# -- the row itself ----------------------------------------------------------


def _record(*members: dict[str, object], **default_ctor: bool) -> dict[str, object]:
    return {
        "kind": "CXXRecordDecl",
        "name": "S",
        "tagUsed": "struct",
        "definitionData": {
            "defaultCtor": default_ctor,
            "copyCtor": {"simple": True},
            "dtor": {"simple": True},
        },
        "inner": list(members),
    }


_INT_FIELD = {"kind": "FieldDecl", "name": "x", "type": {"qualType": "int"}}


def _constructor(how: str, **more: object) -> dict[str, object]:
    return {"kind": "CXXConstructorDecl", "explicitlyDefaulted": how, **more}


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        (_record(_INT_FIELD, exists=True, needsImplicit=True), "implicit"),
        # The same class once the header default-constructs it.
        (
            _record(_INT_FIELD, _constructor("default", isImplicit=True), exists=True),
            "implicit",
        ),
        # Used in a context that found it deleted.
        (
            _record(_INT_FIELD, _constructor("deleted", isImplicit=True), exists=True),
            None,
        ),
        (_record(_INT_FIELD, _constructor("default"), exists=True), "defaulted"),
        (_record(_INT_FIELD, _constructor("deleted"), exists=True), None),
        (
            _record(
                {"kind": "AccessSpecDecl", "access": "private"},
                _constructor("default"),
                exists=True,
            ),
            None,
        ),
        (_record(_INT_FIELD, exists=False), None),
    ],
)
def test_the_default_constructor_row_reads_the_class_not_its_use(
    record: dict[str, object], expected: str | None
) -> None:
    assert special_members(record, {}).get("default") == expected


# -- castxml: implicit members are functions ----------------------------------


def _castxml_members(scope: str, present: set[str], mangled_scope: str) -> list:
    q = f"{scope}S"
    ctor = SYNTHETIC_CTOR_KEY_PREFIX
    rows = {
        "copy": (f"{ctor}a::S(const S&)", "S", f"const {q}&"),
        "move": (f"{ctor}a::S(S&&)", "S", f"{q}&&"),
        "copy-assign": (f"_ZN{mangled_scope}aSERKS_", "operator=", f"const {q}&"),
        "move-assign": (f"_ZN{mangled_scope}aSEOS_", "operator=", f"{q}&&"),
        "destroy": ("~a::S", "~S", None),
    }
    return [
        Function(
            name=name,
            mangled=key,
            return_type="",
            params=(
                [
                    Param(
                        name="",
                        # CastXML spells the record by its bare name and says
                        # beside it which record that is.
                        type=parameter.replace(q, "S"),
                        type_identities_fact=Fact.present((q,), producer="castxml"),
                    )
                ]
                if parameter
                else []
            ),
            visibility=Visibility.HIDDEN,
            is_compiler_generated=True,
            is_inline=True,
            declared_in_headers_fact=Fact.present(True, producer="castxml"),
            in_public_contract_fact=Fact.present(True, "public header"),
            binary_exported_fact=Fact.present(False, producer="castxml"),
        )
        for operation, (key, name, parameter) in rows.items()
        if operation in present
    ]


def _castxml_side(present: set[str], *, inline: str = "") -> AbiSnapshot:
    scope = f"a::{inline}::" if inline else "a::"
    mangled = f"1a{len(inline)}{inline}1S" if inline else "1a1S"
    return AbiSnapshot(
        library="liba.so",
        version="1",
        functions=_castxml_members(scope, present, mangled),
        types=[
            RecordType(
                name="S",
                kind="struct",
                size_bits=32,
                qualified_name=f"{scope}S",
                entity_id=entity_id_for_type((Namespace("a"),), "S"),
            )
        ],
        from_headers=True,
    )


_ALL = {"copy", "move", "copy-assign", "move-assign", "destroy"}
_MOVES = {"move", "move-assign"}


@pytest.mark.parametrize("extra", [{"move"}, {"move-assign"}, _MOVES])
def test_a_move_that_comes_or_goes_beside_its_copy_adds_and_removes_nothing(
    extra: set[str],
) -> None:
    with_moves = _castxml_side(_ALL - _MOVES | extra)
    without = _castxml_side(_ALL - _MOVES)
    for old, new in ((with_moves, without), (without, with_moves)):
        kinds = {c.kind for c in compare(old, new).changes}
        assert not kinds & (
            _REMOVED | {ChangeKind.FUNC_ADDED, ChangeKind.OVERLOAD_ADDED}
        )


@pytest.mark.parametrize("operation", ["copy", "copy-assign", "destroy"])
def test_an_operation_nothing_serves_is_still_lost(operation: str) -> None:
    lost = {operation, {"copy": "move", "copy-assign": "move-assign"}.get(operation)}
    result = compare(_castxml_side(_ALL), _castxml_side(_ALL - lost))
    assert result.verdict is Verdict.API_BREAK
    assert ChangeKind.INLINE_FUNCTION_REMOVED in {c.kind for c in result.changes}


@pytest.mark.parametrize("names", list(itertools.permutations(["", "v1", "v2"], 2)))
def test_a_class_crossing_an_inline_namespace_keeps_its_implicit_members(
    names: tuple[str, str],
) -> None:
    old, new = (_castxml_side(_ALL, inline=name) for name in names)
    changed = {
        c.symbol
        for c in compare(old, new).changes
        if c.kind in _REMOVED
        or c.kind in {ChangeKind.FUNC_ADDED, ChangeKind.FUNC_PARAMS_CHANGED}
    }
    assert changed == set()


def test_a_spelled_copy_constructor_is_still_compared_by_its_parameter() -> None:
    """Only a synthesized member takes the class itself by rule."""
    sides = []
    for inline in ("", "v1"):
        side = _castxml_side({"copy"}, inline=inline)
        side.declarations.functions[0].is_compiler_generated = False
        side.declarations.functions[0].is_compiler_generated_fact = Fact.present(False)
        sides.append(side)
    result = compare(*sides)
    assert ChangeKind.FUNC_PARAMS_CHANGED in {c.kind for c in result.changes}


def test_the_two_argument_form_is_symmetric_in_what_it_keeps() -> None:
    copy = {f.mangled: f for f in _castxml_members("a::", {"copy"}, "1a1S")}
    both = {f.mangled: f for f in _castxml_members("a::", {"copy", "move"}, "1a1S")}
    assert drop_replaced_implicit_members(both, copy).keys() == copy.keys()
    assert drop_replaced_implicit_members(copy, {}).keys() == copy.keys()


# -- graph nodes --------------------------------------------------------------


@pytest.mark.parametrize(
    ("symbol", "attrs", "declared"),
    [
        ("_ZN1BC1ERKS_", {}, False),
        ("_ZN1BaSERKS_", {}, False),
        ("_ZN1BD1Ev", {}, False),
        ("_ZN1BC1ERKS_", {"visibility": "public_header"}, True),
        ("_ZN1B3runEv", {}, True),
        ("_Z4freev", {}, True),
        ("c_function", {}, True),
    ],
)
def test_only_an_unattributed_special_member_is_no_declaration(
    symbol: str, attrs: dict[str, str], declared: bool
) -> None:
    node = GraphNode(
        id=f"decl://{symbol}", kind="source_decl", label=symbol, attrs=attrs
    )
    graph = SourceGraphSummary(nodes=[node], edges=[])
    assert (node.id in declared_node_ids(graph)) is declared
