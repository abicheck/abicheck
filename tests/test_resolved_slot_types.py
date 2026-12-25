"""The pieces that decide whether a slot kept its type, without a compiler."""

from __future__ import annotations

import json

import pytest

from abicheck.compare.same_type_slots import ResolvedSlots, drop_same_type_respellings
from abicheck.extract.headers.castxml.macro_function_types import (
    function_under_declarator,
)
from abicheck.extract.headers.clang.type_text import split_return
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.resolved_type import (
    RETURN_SLOT,
    TYPEDEF_SLOT,
    arithmetic,
    array,
    function,
    leaf,
    parameter,
    parameter_slot,
    pointer,
    qualify,
    render,
    slot_key,
    spells_unnamed_record,
)
from abicheck.serialization import snapshot_from_dict, snapshot_to_json


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("unsigned long", "long unsigned int"),
        ("signed short", "short int"),
        ("_Bool", "bool"),
        ("long long", "signed long long int"),
    ],
)
def test_specifier_order_names_one_builtin(one: str, other: str) -> None:
    assert arithmetic(one) == arithmetic(other)


@pytest.mark.parametrize(
    ("one", "other"),
    [("char", "signed char"), ("long", "long long"), ("float", "double")],
)
def test_distinct_builtins_stay_distinct(one: str, other: str) -> None:
    assert arithmetic(one) != arithmetic(other)


def test_language_adjustments() -> None:
    """[dcl.fct]/5, [dcl.ref]/6 and [dcl.array]/1, written out by hand."""
    integer = arithmetic("int")
    assert integer is not None
    assert render(parameter(array(integer, "4"))) == "int*"
    assert render(parameter(qualify(integer, "const"))) == "int"
    assert render(parameter(function(integer, [], False))) == "{()->int}*"
    assert render(pointer(pointer(integer, "&&"), "&")) == "int&"
    assert render(pointer(pointer(integer, "&&"), "&&")) == "int&&"
    grid = array(array(integer, "3"), "2")
    assert render(grid) == "int[2][3]"
    assert render(qualify(grid, "const")) == "int const[2][3]"
    assert render(qualify(pointer(integer), "const")) == "int* const"


def test_only_an_unnamed_record_is_spelled_by_members() -> None:
    assert spells_unnamed_record("struct[8]{a::int;}*")
    assert spells_unnamed_record("{(union{a::int;}*)->int}*")
    assert not spells_unnamed_record("{(n::my_struct*)->int}*")


@pytest.mark.parametrize(
    ("declared", "result"),
    [
        ("int (int)", "int"),
        ("const L *(int, char) const", "const L *"),
        ("std::function<int (int)> (int) noexcept", "std::function<int (int)>"),
        ("auto () const -> decltype(h())", "decltype(h())"),
        ("uint8_t (*())[4]", "uint8_t (*)[4]"),
        ("A::T (*(int))(int) const", "A::T (*)(int) const"),
        ("int (C::*(int) const)(int) const", "int (C::*)(int) const"),
        ("int (*(*(int))(char))[3]", "int (*(*)(char))[3]"),
    ],
)
def test_the_result_of_a_function_type(declared: str, result: str) -> None:
    split = split_return({"qualType": declared})
    assert split is not None
    assert split["qualType"] == result


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("CB int (*)(int)", "CB int (int)"),
        (
            "CB int ((*[2]))(int) __attribute__((ms_abi))",
            "int (int) __attribute__((ms_abi))",
        ),
        ("CB void (**)(void)", "CB void (void)"),
        ("CB L *(*)(char *)", "CB L * (char *)"),
        ("cb_t", None),
        ("CB int", None),
    ],
)
def test_the_function_under_a_macro_attribute(
    declared: str, expected: str | None
) -> None:
    assert function_under_declarator(declared) == expected


def _side(slots: dict[str, str] | None, *types: str) -> AbiSnapshot:
    function_ = Function(
        name="use",
        mangled="use",
        return_type=types[0],
        params=[Param(name=f"p{i}", type=t) for i, t in enumerate(types[1:])],
        is_extern_c=True,
    )
    return AbiSnapshot(
        library="lib",
        version="1",
        functions=[function_],
        from_headers=True,
        ast_producer="castxml",
        resolved_slot_types=slots,
    )


def _change(kind: ChangeKind, old: str, new: str) -> Change:
    return Change(kind=kind, symbol="use", description="", old_value=old, new_value=new)


_P0, _P1 = (slot_key(parameter_slot(i), "use") for i in range(2))


@pytest.mark.parametrize(
    ("old_slots", "new_slots", "dropped"),
    [
        ({_P0: "n::L*", _P1: "int"}, {_P0: "n::L*", _P1: "int"}, True),
        ({_P0: "n::L*", _P1: "int"}, {_P0: "m::L*", _P1: "int"}, False),
        # The neighbour kept its spelling and changed its type.
        ({_P0: "n::L*", _P1: "int"}, {_P0: "n::L*", _P1: "double"}, False),
        # One side resolved nothing: the written difference stands.
        ({_P0: "n::L*", _P1: "int"}, {_P1: "int"}, False),
        ({_P0: "n::L*", _P1: "int"}, None, False),
    ],
)
def test_a_parameter_finding_needs_both_sides_types(
    old_slots: dict[str, str], new_slots: dict[str, str] | None, dropped: bool
) -> None:
    old, new = (
        _side(old_slots, "int", "L *", "T"),
        _side(new_slots, "int", "n::L *", "T"),
    )
    change = _change(ChangeKind.FUNC_PARAMS_CHANGED, "L *, T", "n::L *, T")
    assert (drop_same_type_respellings([change], old, new) == []) is dropped


def test_a_word_the_resolved_text_omits_keeps_the_finding() -> None:
    key = slot_key(RETURN_SLOT, "use")
    old, new = _side({key: "int*"}, "int *"), _side({key: "int*"}, "_Atomic int *")
    change = _change(ChangeKind.FUNC_RETURN_CHANGED, "int *", "_Atomic int *")
    assert drop_same_type_respellings([change], old, new) == [change]


def test_two_producers_prove_equality_but_no_difference() -> None:
    key = slot_key(RETURN_SLOT, "use")
    old, new = _side({key: "int*"}, "T *"), _side({key: "double*"}, "T *")
    assert ResolvedSlots(old, new).resolved_change(key, "T *", "T *") == (
        "int*",
        "double*",
    )
    new.ast_producer = "clang"
    assert ResolvedSlots(old, new).resolved_change(key, "T *", "T *") is None


def test_a_retargeted_alias_owns_its_change() -> None:
    key, alias = slot_key(RETURN_SLOT, "use"), slot_key(TYPEDEF_SLOT, "n::T")
    old = _side({key: "int*", alias: "int"}, "T *")
    new = _side({key: "long*", alias: "long"}, "T *")
    assert ResolvedSlots(old, new).resolved_change(key, "T *", "T *") is None


def test_the_table_survives_storage() -> None:
    table = {_P0: "n::L*", slot_key(TYPEDEF_SLOT, "n::T"): render(leaf("n::L"))}
    loaded = snapshot_from_dict(
        json.loads(snapshot_to_json(_side(table, "int", "L *")))
    )
    assert loaded.resolved_slot_types == table
    absent = snapshot_from_dict(json.loads(snapshot_to_json(_side(None, "int", "L *"))))
    assert not absent.resolved_slot_types
