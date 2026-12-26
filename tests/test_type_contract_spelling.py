# SPDX-License-Identifier: Apache-2.0
"""Which function-pointer types are called the same way."""

from __future__ import annotations

import pytest

from abicheck.model.type_contract_spelling import calls_alike, without_qualifiers

ALIKE = (
    ("int (*)(char *)", "int (*)(const char *)"),
    ("int (*)(int)", "int (*)(int) noexcept"),
    ("void (*(*)(int))(char *)", "void (*(*)(int))(const char *)"),
    ("void (*[3])(char *)", "void (*[3])(const char *)"),
    ("int (D::*)(int)", "int (D::*)(int) const"),
    ("int (*D::*)(int)", "int (*D::*)(int) noexcept"),
    # Behind a further ``*`` or ``&`` the qualifier is a promise as well.
    ("int (D::*&&)(int)", "int (D::*const &&)(int) const"),
    ("int (D::**)(int)", "int (D::*const *)(int) const"),
)
OTHER = (
    ("int (*)(int)", "long (*)(int)"),
    ("int (*)(int)", "int (*)(int, int)"),
    ("int (*)(int)", "int (*const)(int)"),
    ("int (*)(V<char>)", "int (*)(V<const char>)"),
    ("int (*)(int)", "int (*)(int)"),
    # Only the caller's pointer is qualified; its type still converts.
    ("int (D::*&&)(int)", "int (D::*const &&)(int)"),
    ("int (**)(int)", "int (*const *)(int)"),
    # A pointer to an array, or to a member that is one, is no function type.
    ("int (*)[3]", "const int (*)[3]"),
    ("R (D::*)[2][3]", "const R (D::*)[2][3]"),
    ("R (D::*const &&)[2][3]", "const R (D::*const &&)[2][3]"),
    ("char *", "const char *"),
    ("int (*", "int (*const"),
)


@pytest.mark.parametrize(
    ("old", "new", "alike"),
    [(*pair, True) for pair in ALIKE] + [(*pair, False) for pair in OTHER],
)
def test_calls_alike(old: str, new: str, alike: bool) -> None:
    assert calls_alike(old, new) is alike
    assert calls_alike(new, old) is alike


@pytest.mark.parametrize(
    "spelling", ["const int *", "int const *", "int *const", "volatile int *const"]
)
def test_a_qualifier_is_dropped_wherever_it_stands(spelling: str) -> None:
    assert without_qualifiers(spelling) == without_qualifiers("int *")
    assert without_qualifiers("constant_t *") != without_qualifiers("ant_t *")
