# SPDX-License-Identifier: Apache-2.0
"""A declaration that changes its type to or from ``std::string``.

libstdc++ puts the ``cxx11`` ABI tag on a function or variable whose type its
parameters do not show. ``error make()`` -> ``std::string make()`` therefore
changes the exported name although both sides select one libstdc++ ABI. The model
of the same rule is ``tag_changes_name`` in ``formal/lean/AbiLean/SyclHostSlots.lean``.
"""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.compare.glibcxx_dual_abi import without_retyped
from abicheck.model import AbiSnapshot, Function, Visibility

PAIR = [("_Z4makev", "_Z4makeB5cxx11v")]


@pytest.mark.parametrize(
    ("before", "after", "is_flip"),
    [
        ("std::string", "std::string", True),
        ("std::string", "std::__cxx11::basic_string<char>", True),
        ("const std::string&", "const std::string&", True),
        ("name_t", "name_t", True),  # an alias of the string on both sides
        ("std::list<int>", "std::string", True),
        ("", "std::string", True),  # binary only: the type is unknown
        ("lib::error", "std::string", False),
        ("int", "std::vector<std::string>", False),
        ("lib::error*", "std::string*", False),
    ],
)
@pytest.mark.parametrize("forward", [True, False])
def test_a_changed_type_is_not_an_abi_flip(
    before: str, after: str, is_flip: bool, forward: bool
) -> None:
    old, new = {PAIR[0][0]: before}, {PAIR[0][1]: after}
    if not forward:
        old, new = {PAIR[0][0]: after}, {PAIR[0][1]: before}
    assert without_retyped(PAIR, old, new) == (PAIR if is_flip else [])


def _function(namespace: str, tagged: bool) -> Function:
    tag = "B5cxx11" if tagged else ""
    return Function(
        name="make",
        mangled=f"_ZN{len(namespace)}{namespace}4make{tag}Ev",
        return_type="std::string" if tagged else "lib::error",
        visibility=Visibility.PUBLIC,
    )


def test_each_function_that_gains_the_tag_is_named() -> None:
    """Two functions of one name are two findings, and neither blames the build."""
    spaces = ["alpha", "beta"]
    old, new = (
        AbiSnapshot(
            library="libx.so",
            version=str(tagged),
            functions=[_function(space, tagged) for space in spaces],
        )
        for tagged in (False, True)
    )
    result = compare(old, new)
    tags = [c for c in result.changes if c.kind is ChangeKind.ABI_TAG_CHANGED]
    assert sorted(c.symbol for c in tags) == ["_ZN4beta4makeEv", "_ZN5alpha4makeEv"]
    kinds = {c.kind for c in result.changes}
    assert ChangeKind.GLIBCXX_DUAL_ABI_CHANGED not in kinds
    assert result.verdict is Verdict.BREAKING
