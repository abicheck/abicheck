"""A declarator pattern reads any spelling in time that follows its length.

A type spelling comes from a header or from debug information, so a hostile or
a generated one must not stop a comparison. A repetition whose alternatives can
take the same text needs 2^n steps on n repeats before it refuses the spelling:
60 repeats would never end. Every unit below is repeated that often, alone and
in pairs, before an end that no pattern accepts.
"""

from __future__ import annotations

import time
from itertools import product

import pytest

from abicheck.buildsource.type_graph_names import _DECLARATOR_ONLY_RE
from abicheck.compare.callable_pointee_cv import (
    callable_pointer_levels,
    without_result_marker,
)

UNITS = (" ", "&", "*", "^", "::", "::*", " ::*", "A::*", "const", "const ", "const::*")
SPELLINGS = [f"{a}{b}" * 60 for a, b in product(UNITS, ("", *UNITS))]


def _seconds(run: object, *args: str) -> float:
    start = time.process_time()
    run(*args)  # type: ignore[operator]
    return time.process_time() - start


@pytest.mark.parametrize("start", ["", "(&", "(*", "(A::*"])
def test_no_repeated_unit_makes_a_pattern_backtrack(start: str) -> None:
    for repeated in SPELLINGS:
        text = f"{start}{repeated}!"
        assert _seconds(_DECLARATOR_ONLY_RE.match, text) < 1
        assert _seconds(callable_pointer_levels, text, text) < 1
        assert _seconds(without_result_marker, text) < 1


@pytest.mark.parametrize(
    ("group", "owner"),
    [
        ("*", None),
        ("&&", None),
        ("* const *volatile", None),
        ("A::*", "A"),
        ("constant::*const", "constant"),
        ("A::*B::C::*", "B::C"),
    ],
)
def test_a_declarator_is_still_read(group: str, owner: str | None) -> None:
    found = _DECLARATOR_ONLY_RE.match(group)
    assert found is not None
    assert found["owner"] == owner
