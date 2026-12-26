# SPDX-License-Identifier: Apache-2.0
"""The qualifiers in a function template's row are the function's own."""

from __future__ import annotations

from itertools import product

import pytest

from abicheck.extract.headers.clang.source_names import _parameters

#: Exception specifications whose text holds what a member qualifier looks like.
SPECIFICATIONS = (
    "",
    " noexcept",
    " noexcept(noexcept(static_cast<const T &&>(event)))",
    " noexcept(sizeof(T const &) > 1 && sizeof(T volatile *) > 1)",
    " throw(const T &)",
)


@pytest.mark.parametrize("written", SPECIFICATIONS)
@pytest.mark.parametrize(
    "own",
    [
        c + v + r
        for c, v, r in product(("", " const"), ("", " volatile"), ("", " &", " &&"))
    ],
)
def test_an_exception_specification_adds_no_qualifier(own: str, written: str) -> None:
    node = {
        "kind": "CXXMethodDecl",
        "type": {"qualType": f"T (T &){own}{written}"},
        "inner": [{"kind": "ParmVarDecl", "type": {"qualType": "T &"}}],
    }
    assert _parameters(node, (("T",),)) == (["type-param-0 &"], own)
