"""L4 source replay reads default-argument edits with the C++ meaning.

A default argument is substituted at the caller's compile time, so per
parameter:

- gaining a default breaks nothing (no finding: the header tier's convention);
- a changed default reaches only recompiled callers, which still compile
  (``default_argument_changed``, COMPATIBLE, the same event as the header tier's
  ``param_default_value_changed``);
- a removed default makes a call that omitted the argument fail to compile
  (``param_default_value_removed``, API_BREAK).

Bug class (2026-12-05): replay reported every edit, including an added
default, as one API_BREAK kind, so the same edit read COMPATIBLE at L2 and
API_BREAK at L4. The oracle below works per parameter index on the declared
defaults; it shares no code with the detector, which aligns the extractor's
spelling from the end. Every old/new pair of a small domain is enumerated, in
both extractor spellings (clang ``p<i>=``, castxml ``<name>=``), with default
expressions that contain a comma.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceEntity
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.checker_policy import API_BREAK_KINDS, COMPATIBLE_KINDS, ChangeKind

K = ChangeKind
_VALUES = ("1", "2", "g(1, 2)")
_ARITY = 3


def _default_lists(arity: int) -> list[tuple[str | None, ...]]:
    """Every legal default assignment: C++ defaults form a parameter suffix."""
    out: list[tuple[str | None, ...]] = []
    for start in range(arity + 1):
        for vals in itertools.product(_VALUES, repeat=arity - start):
            out.append((None,) * start + tuple(vals))
    return out


def _spell(defaults: tuple[str | None, ...], style: str, names: str) -> str:
    return ",".join(
        f"{'p' + str(i) if style == 'clang' else names[i]}={v}"
        for i, v in enumerate(defaults)
        if v is not None
    )


def _oracle(old: tuple[str | None, ...], new: tuple[str | None, ...]) -> set[K]:
    kinds: set[K] = set()
    for o, n in zip(old, new, strict=True):
        if o is not None and n is None:
            kinds.add(K.PARAM_DEFAULT_VALUE_REMOVED)
        elif o is not None and n is not None and o != n:
            kinds.add(K.DEFAULT_ARGUMENT_CHANGED)
    return kinds


def _surface(value: str) -> SourceAbiSurface:
    return SourceAbiSurface(
        reachable_declarations=[
            SourceEntity(
                id="f",
                kind="function",
                qualified_name="f",
                mangled_name="_Z1fiii",
                signature_hash="sig",
                value=value,
            )
        ]
    )


_CASES = [
    (old, new, style, names)
    for old, new in itertools.product(_default_lists(_ARITY), repeat=2)
    for style in ("clang", "castxml")
    # castxml keys by name: the new side may rename its parameters.
    for names in (("abc",) if style == "clang" else ("abc", "xyz"))
]


@pytest.mark.parametrize(("old", "new", "style", "new_names"), _CASES)
def test_replay_default_argument_kinds_follow_the_language_rule(
    old: tuple[str | None, ...],
    new: tuple[str | None, ...],
    style: str,
    new_names: str,
) -> None:
    changes = diff_source_abi(
        _surface(_spell(old, style, "abc")), _surface(_spell(new, style, new_names))
    )
    assert {c.kind for c in changes} == _oracle(old, new)


def test_the_two_kinds_carry_the_meaning_of_the_edit() -> None:
    assert K.DEFAULT_ARGUMENT_CHANGED in COMPATIBLE_KINDS
    assert K.PARAM_DEFAULT_VALUE_REMOVED in API_BREAK_KINDS


def test_the_domain_covers_add_change_remove_and_rename() -> None:
    """Vacuity guard: each outcome of the oracle occurs in the domain."""
    seen = {frozenset(_oracle(o, n)) for o, n, _, _ in _CASES}
    assert frozenset() in seen
    assert frozenset({K.DEFAULT_ARGUMENT_CHANGED}) in seen
    assert frozenset({K.PARAM_DEFAULT_VALUE_REMOVED}) in seen
    assert (
        frozenset({K.DEFAULT_ARGUMENT_CHANGED, K.PARAM_DEFAULT_VALUE_REMOVED}) in seen
    )
