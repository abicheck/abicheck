# SPDX-License-Identifier: Apache-2.0
"""``one::T *`` against ``two::T *`` is a change even when both read ``T *``."""

from __future__ import annotations

import pytest

from abicheck.compare.type_identity_changes import identity_change
from abicheck.model import Fact


def _ids(*names: str) -> Fact[tuple[str, ...]]:
    return Fact.present(names)


@pytest.mark.parametrize(
    ("old", "new", "before", "after", "expected"),
    [
        ("T *", "T *", "one::T", "two::T", ("one::T *", "two::T *")),
        ("const T &", "const T &", "T", "n::T", ("const T &", "const n::T &")),
        ("T *", "T *", "one::T", "one::T", None),
        # Another leaf, or another spelling: the spelling detectors report it.
        ("T *", "T *", "one::T", "one::U", None),
        ("T *", "T **", "one::T", "two::T", None),
        # Spelled through an alias, which is its own entity.
        ("alias_t", "alias_t", "one::T", "two::T", None),
        # One argument list in two notations.
        ("B<int> *", "B<int> *", "n::B<int>", "n::B<int >", None),
    ],
)
def test_identity_change(
    old: str, new: str, before: str, after: str, expected: tuple[str, str] | None
) -> None:
    assert identity_change(old, new, _ids(before), _ids(after)) == expected


@pytest.mark.parametrize(
    "unknown", [None, Fact.not_collected(), Fact.present(()), Fact.present(("a", "b"))]
)
def test_an_unknown_identity_states_nothing(unknown) -> None:
    known = _ids("one::T")
    assert identity_change("T *", "T *", known, unknown) is None
    assert identity_change("T *", "T *", unknown, known) is None
