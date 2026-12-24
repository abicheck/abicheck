# SPDX-License-Identifier: Apache-2.0
"""``new T[n]`` stores a count iff the class's own ``delete[]`` takes a size.

The Itanium ABI rule (2.7) is the oracle, stated per declared set."""

from __future__ import annotations

import itertools

import pytest

from abicheck.compare.array_cookie import diff_array_cookie
from abicheck.model import AbiSnapshot, Fact, Function, RecordType, Visibility

#: declared parameter manglings -> cookie; ``None`` where the ABI rule alone
#: does not decide (both forms, or an aligned one).
COOKIE: dict[tuple[str, ...], bool | None] = {
    (): False,
    ("Pv",): False,
    ("Pvm",): True,
    ("Pvj",): True,
    ("Pv", "Pvm"): None,
    ("PvSt11align_val_t",): None,
}


def snap(
    declared: tuple[str, ...],
    *,
    trivial: bool | None = True,
    bases: Fact | None = None,
    present: bool = True,
) -> AbiSnapshot:
    record = RecordType(name="S", kind="struct", is_trivially_copyable=trivial)
    none = Fact.present([]) if bases is None else bases
    record.bases_fact, record.virtual_bases_fact = none, Fact.present([])
    functions = [
        Function(
            name="S::operator delete[]",
            mangled=f"_ZN1SdaE{parameters}",
            return_type="void",
            visibility=Visibility.PUBLIC,
        )
        for parameters in declared
    ]
    types = [record] if present else []
    return AbiSnapshot(library="l", version="1", functions=functions, types=types)


@pytest.mark.parametrize(("old", "new"), list(itertools.product(COOKIE, repeat=2)))
def test_reported_exactly_when_the_count_appears_or_goes(old, new) -> None:  # type: ignore[no-untyped-def]
    was, now = COOKIE[old], COOKIE[new]
    expected = None not in (was, now) and was != now
    changes = diff_array_cookie(snap(old), snap(new))
    assert [c.symbol for c in changes] == ["S"] * expected
    if changes:
        assert (changes[0].new_value == "element count stored") is now


def test_a_destructor_or_a_base_can_decide_instead() -> None:
    plain, sized = ("Pv",), ("Pvm",)
    for trivial in (False, None):
        assert not diff_array_cookie(snap(plain), snap(sized, trivial=trivial))
    derived = Fact.present(["B"])
    unread = Fact.not_collected()
    for bases in (derived, unread):
        assert not diff_array_cookie(snap((), bases=bases), snap(sized))
        # Its own function on both sides hides whatever a base declares.
        assert diff_array_cookie(snap(plain, bases=bases), snap(sized, bases=bases))
    assert not diff_array_cookie(snap(plain), snap(sized, present=False))
