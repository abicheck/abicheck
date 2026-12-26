# SPDX-License-Identifier: Apache-2.0
"""``compare/template_head_losses`` against the rule it implements.

The oracle enumerates argument lists over a small universe and asks, by the
language rule for one argument and one parameter, which head accepts which.
A head that refuses a list the old head accepted must be reported and no other.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

from abicheck.compare.template_head_losses import CONDITION, MANDATORY, head_loss
from abicheck.compare.type_identity_changes import identity_change
from abicheck.model import Fact, source_name_table as keys
from abicheck.model.type_identifiers import type_identifiers
from tests.unit.compare.test_source_names import found, snap

T = {"kind": "type"}
U8 = {"kind": "value", "type": "unsigned char"}
S8 = {"kind": "value", "type": "signed char"}
INT = {"kind": "value", "type": "int"}
AUTO = {"kind": "value", "type": "auto"}
DEFAULT = {"default": True}
PACK = {"pack": True}

#: An argument is a type or an integer; the values tell the widths apart.
ARGUMENTS: tuple[Any, ...] = ("char", -1, 100, 200, 2**40)
RANGE = {
    "unsigned char": (0, 255),
    "signed char": (-128, 127),
    "int": (-(2**31), 2**31),
}


def takes(param: dict[str, Any], argument: Any) -> bool:
    if param["kind"] == "type":
        return isinstance(argument, str)
    if isinstance(argument, str):
        return False
    if param["type"] == "auto":
        return True
    low, high = RANGE[param["type"]]
    return low <= argument <= high


def accepts(head: list[dict[str, Any]], arguments: tuple[Any, ...]) -> bool:
    rest = list(arguments)
    for param in head:
        if param.get("pack"):
            return all(takes(param, a) for a in rest)
        if rest:
            if not takes(param, rest.pop(0)):
                return False
        elif not param.get("default"):
            return False
    return not rest


def heads() -> list[list[dict[str, Any]]]:
    out = []
    for size in (1, 2):
        for params in itertools.product((T, U8, S8, INT, AUTO), repeat=size):
            for tail in ({}, DEFAULT, PACK):
                out.append([*params[:-1], {**params[-1], **tail}])
    return out


def test_a_loss_is_reported_exactly_when_an_argument_list_is_refused() -> None:
    lists = [p for n in range(4) for p in itertools.product(ARGUMENTS, repeat=n)]
    accepted = [
        (head, frozenset(a for a in lists if accepts(head, a))) for head in heads()
    ]
    assert len(accepted) == 90
    for (old, before), (new, after) in itertools.product(accepted, repeat=2):
        # A default taken from a shared position is the default table's change.
        if any(
            a.get("default") and not (b.get("default") or b.get("pack"))
            for a, b in zip(old, new, strict=False)
        ):
            continue
        assert (head_loss(old, new) is None) is (before <= after), (old, new)


def condition(text: str, **extra: Any) -> dict[str, Any]:
    return {"kind": "value", "type": "x", "condition": text, "default": True, **extra}


IS = "std::enable_if_t<std::is_%s<type-param-0>::value, int>"


@pytest.mark.parametrize(
    ("old", "new", "loss"),
    [
        ([T], [T, condition(IS % "integral")], CONDITION),
        (
            [T, condition(IS % "arithmetic")],
            [T, condition(IS % "integral")],
            CONDITION,
        ),
        ([T, condition(IS % "integral")], [T], None),
        # One condition in the spellings of C++11, 14 and 17.
        (
            [T, condition(IS % "integral")],
            [T, condition("std::enable_if_t<std::is_integral_v<type-param-0>, int>")],
            None,
        ),
        (
            [T, condition(IS % "integral")],
            [
                T,
                condition(
                    "typename std::enable_if<"
                    "std::is_integral<type-param-0>::value, int>::type"
                ),
            ],
            None,
        ),
        ([T], [T, T], MANDATORY),
        ([T], [T, {**T, "default": True}], None),
    ],
)
def test_a_condition_is_no_argument_a_caller_writes(
    old: list[dict[str, Any]], new: list[dict[str, Any]], loss: str | None
) -> None:
    result = head_loss(old, new)
    assert (result and result[0]) == loss


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("mine::fits<type-param-0>::value", "mine::fits_v<type-param-0>"),
        ("mine::fits_v<type-param-0>", "mine::fits<type-param-0>::value"),
    ],
)
def test_only_the_standard_library_shorthands_are_one_condition(
    old: str, new: str
) -> None:
    """A library's own ``fits_v`` may be any constant, not ``fits<T>::value``."""
    before, after = (
        [T, condition(f"std::enable_if<{text}, int>::type")] for text in (old, new)
    )
    result = head_loss(before, after)
    assert result and result[0] == CONDITION


def test_deduction_needs_the_exact_value_type() -> None:
    """``f(Buf<N>)`` with ``unsigned char N`` does not deduce from ``Buf<int>``."""
    assert head_loss([U8], [INT]) is None
    assert head_loss([U8], [INT], deduced=lambda _: True) is not None


def rows(*overloads: tuple[list[Any], list[Any], bool | None]) -> dict[str, Any]:
    return {f"{keys.TYPED_HEAD}function f": [list(row) for row in overloads]}


def table(extra: dict[str, Any]) -> dict[str, Any]:
    return {keys.TEMPLATES_MODELLED: keys.HEADS_MODELLED, **extra}


SIG = ["int", ["type-param-0"], ""]


def test_an_overload_with_the_old_head_keeps_every_call() -> None:
    old = snap(table(rows((SIG, [T], None))))
    kept = snap(table(rows((SIG, [T], None), (SIG, [T, T], None))))
    lost = snap(table(rows((SIG, [T, T], None))))
    assert found(old, kept) == []
    assert found(old, lost) == [("mandatory_template_param_added", "f")]
    # An older baseline has no head to compare with.
    assert found(snap({keys.TEMPLATES_MODELLED: ""}), lost) == []


def test_a_condition_split_over_overloads_is_a_risk() -> None:
    def constrained(kind: str) -> tuple[list[Any], list[Any], None]:
        return SIG, [T, condition(IS % kind)], None

    old = snap(table(rows((SIG, [T], None))))
    one = snap(table(rows(constrained("integral"))))
    two = snap(table(rows(constrained("integral"), constrained("class"))))
    from abicheck.compare.source_names import diff_source_names

    (single,), (split,) = (diff_source_names(old, side) for side in (one, two))
    assert single.kind == split.kind
    assert single.effective_verdict is None
    assert split.effective_verdict is not None
    assert split.modulation_reason


@pytest.mark.parametrize(
    ("before", "after", "reported"),
    [
        ({"members": ["a", ""]}, {"constructors": True}, True),
        ({"members": ["B<int>", "a"]}, {"constructors": True}, True),
        ({"members": ["a"]}, {"members": ["a", "b"]}, False),
        ({"constructors": True}, {"members": ["a"]}, False),
        ({"members": ["a"]}, None, False),
    ],
)
def test_a_class_stops_being_an_aggregate(
    before: dict[str, Any], after: dict[str, Any] | None, reported: bool
) -> None:
    old = snap({f"{keys.AGGREGATE}n::W": before})
    new = snap({f"{keys.AGGREGATE}n::W": after} if after else {"x": ""})
    expected = [("aggregate_initialization_lost", "n::W")] if reported else []
    assert found(old, new) == expected


def pattern(name: str, fields: list[Any], **members: Any) -> dict[str, Any]:
    return {
        keys.TEMPLATE_CLASS + name: [[], fields],
        keys.PATTERN_FACTS + name: members,
    }


FIELD = [["v", "type-param-0"]]


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ({}, {"final": True}, [("type_became_final", "n::B")]),
        ({"align": "8"}, {"align": "32"}, [("type_alignment_changed", "n::B")]),
        (
            {"variables": {"c": ["const int", "4"], "d": ["int", ""]}},
            {"variables": {"c": ["const int", "8"]}},
            [("constant_changed", "n::B::c"), ("var_removed", "n::B::d")],
        ),
        # Turned into an enumerator, the name still answers.
        ({"variables": {"c": ["int", ""]}}, {"enums": {"": {"c": "1"}}}, []),
        ({"variables": {"c": ["int", ""]}}, {"static": {"c()": True}}, []),
        (
            {"enums": {"K": {"A": "0", "B": "1"}}},
            {"enums": {"K": {"A": "1"}}},
            [
                ("enum_member_removed", "n::B::K::B"),
                ("enum_member_value_changed", "n::B::K::A"),
            ],
        ),
        ({"virtual": ["f()"]}, {"virtual": ["f()"]}, []),
        ({"virtual": ["f()"]}, {}, [("type_vtable_changed", "n::B")]),
        ({"static": {"f()": True}}, {"static": {"f()": True, "g()": False}}, []),
        ({"explicit": {"(int)": True}}, {"explicit": {"(int)": False}}, []),
        ({"friends": ["g(const B &)"]}, {}, [("hidden_friend_removed", "n::B::g")]),
    ],
)
def test_the_members_of_an_uninstantiated_pattern(
    before: dict[str, Any], after: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    old = snap(table(pattern("n::B", FIELD, **before)))
    new = snap(table(pattern("n::B", FIELD, **after)))
    assert found(old, new) == expected


def test_a_friend_that_became_a_free_function_is_not_removed() -> None:
    old = snap(table(pattern("n::B", FIELD, friends=["g(const B &)"])))
    free = {
        f"{keys.TEMPLATE_FUNCTION}n::g": [["int", ["const n::B<type-param-0> &"], ""]]
    }
    assert found(old, snap(table({**pattern("n::B", FIELD), **free}))) == []


def test_a_pattern_goes_with_the_template_that_encloses_it() -> None:
    both = table({**pattern("B", FIELD), **pattern("B::It", FIELD)})
    outer = table(pattern("B", FIELD))
    assert found(snap(both), snap(outer)) == [("type_removed", "B::It")]
    assert found(snap(both), snap(table({}))) == [("type_removed", "B")]


def test_a_placeholder_names_no_type() -> None:
    assert type_identifiers("zork(type-param-0 (type-parameter-1-2 *))") == {"zork"}
    assert type_identifiers("std::vector<type-param-0-1>") == {"std::vector", "vector"}
    # A type that is called one of the words is still one.
    assert "param" in type_identifiers("ns::param")


@pytest.mark.parametrize(
    ("written", "before", "after", "expected"),
    [
        ("n::S<int> *", "n::S<int, 4>", "n::S<int, 8>", True),
        ("const S<int> &", "n::S<int, 4>", "n::S<int, 8>", True),
        ("S<int>", "n::S<int, 4>", "n::S<int, 4>", False),
        # Spelled through an alias, which is compared by itself.
        ("Alias", "S<int, 4>", "S<int, 8>", False),
        # Two templates: not one written name completed two ways.
        ("S<int>", "a::S<int, 4>", "b::R<int, 8>", False),
    ],
)
def test_a_written_id_completed_to_another_type(
    written: str, before: str, after: str, expected: bool
) -> None:
    change = identity_change(
        written, written, Fact.present((before,)), Fact.present((after,))
    )
    assert (change is not None) is expected
    if change is not None:
        assert before in change[0] and after in change[1]


def test_rows_are_json() -> None:
    """The tables above are what a dump stores: strings."""
    stored = snap(table(rows((SIG, [T], None)))).cxx_source_names
    assert stored is not None
    assert json.loads(stored[f"{keys.TYPED_HEAD}function f"]) == [[SIG, [T], None]]
