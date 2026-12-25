# SPDX-License-Identifier: Apache-2.0
"""What a new ``template <>`` or list constructor takes from old source.

``tests/test_template_uses_integration.py`` measures the same rules with
compiled clients; here are the inputs a small header does not produce.
"""

from __future__ import annotations

import json

import pytest

from abicheck.compare.rebuilt_selection import (
    added_function_specializations,
    added_list_constructors,
    added_template_list_constructors,
)
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.change_catalog.registry import Verdict

_SYMBOL = "_Z1fIiEiT_"


@pytest.mark.parametrize(
    ("old", "reported"),
    [
        ({f"{keys.TEMPLATE_DEFINED}f": "1"}, True),
        # Only declared, or no template of the old header.
        ({f"{keys.TEMPLATE_DEFINED}f": ""}, False),
        ({f"{keys.TEMPLATE_DEFINED}g": "1"}, False),
        (
            {
                f"{keys.TEMPLATE_DEFINED}f": "1",
                f"{keys.FUNCTION_SPECIALIZATION}{_SYMBOL}": "f",
            },
            False,
        ),
    ],
)
def test_a_specialization_replaces_only_an_instance(
    old: dict[str, str], reported: bool
) -> None:
    new = {f"{keys.FUNCTION_SPECIALIZATION}{_SYMBOL}": "f"}
    found = [change.symbol for change in added_function_specializations(old, new)]
    assert found == ([_SYMBOL] if reported else [])


def _class(*constructors: list[Param], converts: bool = False) -> AbiSnapshot:
    functions = [
        Function(
            name="S",
            mangled=f"_ZN1SC1E{'ilcsd'[index]}",
            return_type="void",
            visibility=Visibility.PUBLIC,
            params=parameters,
        )
        for index, parameters in enumerate(constructors)
    ]
    if converts:
        functions.append(
            Function(
                name="operator int",
                mangled="_ZN1ScviEv",
                return_type="int",
                visibility=Visibility.PUBLIC,
            )
        )
    return AbiSnapshot(
        library="l",
        version="1",
        functions=functions,
        types=[RecordType(name="S", kind="struct", bases=[], virtual_bases=[])],
        from_headers=True,
    )


_PAIR = [Param("a", "int"), Param("b", "int")]
_COPY = [Param("o", "const S &")]


def _list(spelled: str, *more: Param) -> list[Param]:
    return [Param("l", spelled), *more]


@pytest.mark.parametrize(
    ("old", "new", "reported"),
    [
        ([_PAIR], _list("std::initializer_list<int>"), True),
        ([_PAIR], _list("const std::initializer_list<int> &"), True),
        ([_PAIR], _list("std::initializer_list<int>", Param("n", "int", default="1")), True),
        ([_PAIR], _list("std::initializer_list<int>", Param("n", "int")), False),
        ([_PAIR], _list("mine::initializer_list<int>"), False),
        ([_PAIR], _list("std::vector<int>"), False),
        # One of the same elements was there; one of others is new.
        ([_list("std::initializer_list<int>")], _list("initializer_list<int>"), False),
        ([_list("std::initializer_list<long>")], _list("std::initializer_list<int>"), True),
        # Braces could hold nothing or a copy. A copy can become an ``any``.
        ([[], _COPY], _list("std::initializer_list<int>"), False),
        ([[], _COPY], _list("std::initializer_list<any>"), True),
    ],
)  # fmt: skip
def test_a_list_constructor_takes_old_braces(
    old: list[list[Param]], new: list[Param], reported: bool
) -> None:
    found = list(added_list_constructors(_class(*old), _class(*old, new)))
    assert len(found) == reported


@pytest.mark.parametrize(
    ("old", "element", "rejects"),
    [
        (["double"], "int", True),
        (["const double &"], "int", True),
        (["int", "unsigned int"], "int", True),
        (["float"], "double", False),
        (["double"], "float", True),
        (["int"], "double", True),
        (["short", "int"], "long", False),
        # A list cannot take the pointer, so these braces still mean the old one.
        (["double", "char *"], "int", False),
        (["char *"], "int", False),
    ],
)
def test_a_list_that_would_narrow_rejects_the_braces(
    old: list[str], element: str, rejects: bool
) -> None:
    before = [Param(f"p{i}", spelled) for i, spelled in enumerate(old)]
    added = _list(f"std::initializer_list<{element}>")
    (change,) = added_list_constructors(_class(before), _class(before, added))
    assert (change.effective_verdict is Verdict.API_BREAK) is rejects


def test_a_conversion_makes_a_copy_an_element() -> None:
    added = _list("std::initializer_list<int>")
    old, new = _class([], converts=True), _class([], added, converts=True)
    assert len(list(added_list_constructors(old, new))) == 1


def test_a_new_class_has_no_old_source() -> None:
    row = json.dumps([["", ["std::initializer_list<type-param-0>"], ""]])
    new = {
        f"{keys.TEMPLATE_CLASS}X": "[[], []]",
        f"{keys.TEMPLATE_FUNCTION}X::{keys.CONSTRUCTOR}": row,
    }
    assert list(added_template_list_constructors({}, new)) == []
    old = {f"{keys.TEMPLATE_CLASS}X": "[[], []]"}
    assert len(list(added_template_list_constructors(old, new))) == 1
