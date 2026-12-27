# SPDX-License-Identifier: Apache-2.0
"""Who a change of language linkage stops, over every export table.

The oracle links by hand: a client asks for one symbol, a library has a set.
"""

from __future__ import annotations

from itertools import combinations, product

import pytest

from abicheck.checker import compare
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import AbiSnapshot, Fact, Function, Visibility

KIND = "func_language_linkage_changed"
C, CXX = "f", "_Z1fi"
_TABLES = [set(t) for n in range(3) for t in combinations((C, CXX), n)]


def _side(asked: str, exports: set[str], *, inline: bool = False) -> AbiSnapshot:
    """A release whose C++ callers ask for *asked*.

    As the header backends record it, a C++ declaration beside a library with
    the C name alone takes that name.
    """
    recorded = C if exports == {C} else asked
    function = Function(
        name="f",
        mangled=recorded,
        return_type="int",
        visibility=Visibility.PUBLIC,
        is_extern_c=recorded == C,
        is_inline=inline,
        declared_extern_c=(asked == C) if recorded == C else None,
        binary_exported_fact=Fact.present(recorded in exports),
        declared_in_headers_fact=Fact.present(True),
        in_public_contract_fact=Fact.present(True),
    )
    snapshot = AbiSnapshot(library="lib.so", version="1", functions=[function])
    snapshot.elf = ElfMetadata(
        symbols=[ElfSymbol(name=name) for name in sorted({*exports, "other"})]
    )
    return snapshot


def _client(asks: tuple[str, str], old: set[str], new: set[str]) -> str:
    built, links = asks[0] in old, asks[1] in new
    if built and asks[0] not in new:
        return "BREAKING"
    if built and not links:
        return "API_BREAK"
    return "COMPATIBLE" if links else "BREAKING"  # nobody could ever link


def _graded(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    found = [c for c in compare(old, new).changes if c.kind.value == KIND]
    return [
        c.effective_verdict.name if c.effective_verdict else "BREAKING" for c in found
    ]


@pytest.mark.parametrize("old, new", list(product(_TABLES, repeat=2)))
@pytest.mark.parametrize("asks", [(C, CXX), (CXX, C)], ids=["lost", "gained"])
def test_the_grade_is_what_happens_to_a_client(
    asks: tuple[str, str], old: set[str], new: set[str]
) -> None:
    assert _graded(_side(asks[0], old), _side(asks[1], new)) == [
        _client(asks, old, new)
    ]


def test_an_inline_definition_needs_no_export() -> None:
    assert _graded(_side(C, {C, CXX}), _side(CXX, {C, "g"}, inline=True)) == [
        "COMPATIBLE"
    ]


def test_an_unread_export_table_keeps_the_default() -> None:
    old, new = _side(C, {C}), _side(CXX, {C})
    new.elf = None
    assert _graded(old, new) == ["BREAKING"]
