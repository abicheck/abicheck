# SPDX-License-Identifier: Apache-2.0
"""Function extension facts refuse a value that is not theirs."""

from __future__ import annotations

from typing import Any

import pytest

from abicheck.model import Function
from abicheck.storage.declared_language_linkage import (
    DECLARED_LANGUAGE_LINKAGE,
    capture_declared_linkage,
    restore_declared_linkage,
)
from abicheck.storage.extension_fact_types import ExtensionFact
from abicheck.storage.function_specifier_facts import (
    FINAL_MEMBER_FUNCTIONS,
    NOEXCEPT_UNOBSERVED,
)


def _function(symbol: str, declared: bool | None) -> Function:
    return Function(
        name=symbol, mangled=symbol, return_type="int", declared_extern_c=declared
    )


@pytest.mark.parametrize(
    "fact, value",
    [
        (DECLARED_LANGUAGE_LINKAGE, {"f": True, "g": False}),
        (NOEXCEPT_UNOBSERVED, ["f", "g"]),
        (FINAL_MEMBER_FUNCTIONS, {"final": ["f"], "unobserved": []}),
    ],
)
def test_a_value_round_trips(fact: ExtensionFact[Any], value: object) -> None:
    assert fact.decode(fact.encode(value)) == value


@pytest.mark.parametrize(
    "fact, value",
    [
        (DECLARED_LANGUAGE_LINKAGE, ["f"]),
        (DECLARED_LANGUAGE_LINKAGE, {"f": 1}),
        (DECLARED_LANGUAGE_LINKAGE, {"": True}),
        (NOEXCEPT_UNOBSERVED, "f"),
        (NOEXCEPT_UNOBSERVED, [1]),
        (FINAL_MEMBER_FUNCTIONS, {"final": []}),
        (FINAL_MEMBER_FUNCTIONS, {"final": [], "unobserved": None}),
    ],
)
def test_a_malformed_value_is_refused(fact: ExtensionFact[Any], value: object) -> None:
    with pytest.raises(TypeError):
        fact.decode(value)


def test_records_that_disagree_leave_the_linkage_unknown() -> None:
    functions = [
        _function("f", True),
        _function("f", False),
        _function("g", False),
        _function("h", None),
    ]
    rows = capture_declared_linkage(functions)
    assert rows == {"g": False}
    restore_declared_linkage(functions, rows)
    assert [f.declared_extern_c for f in functions] == [None, None, False, None]
