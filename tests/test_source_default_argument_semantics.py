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
expressions that contain a comma (in a call and in a string literal), and
with castxml's empty name for an unnamed parameter.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceEntity
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.checker_policy import API_BREAK_KINDS, COMPATIBLE_KINDS, ChangeKind

K = ChangeKind
_VALUES = ("1'000", "g(1, 2)", '"a,b=2"')
_ARITY = 3
_ABC = ("a", "b", "c")


def _default_lists(arity: int) -> list[tuple[str | None, ...]]:
    """Every legal default assignment: C++ defaults form a parameter suffix."""
    out: list[tuple[str | None, ...]] = []
    for start in range(arity + 1):
        for vals in itertools.product(_VALUES, repeat=arity - start):
            out.append((None,) * start + tuple(vals))
    return out


def _spell(defaults: tuple[str | None, ...], style: str, names: tuple[str, ...]) -> str:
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


_DEFAULT_LISTS = _default_lists(_ARITY)
# CastXML keys by name: the new side may rename or unname its parameters.
_SPELLINGS = [
    ("clang", _ABC),
    ("castxml", _ABC),
    ("castxml", ("x", "y", "z")),
    ("castxml", ("", "", "")),
]


@pytest.mark.parametrize("old", _DEFAULT_LISTS)
@pytest.mark.parametrize(("style", "new_names"), _SPELLINGS)
def test_replay_default_argument_kinds_follow_the_language_rule(
    old: tuple[str | None, ...],
    style: str,
    new_names: tuple[str, ...],
) -> None:
    for new in _DEFAULT_LISTS:
        changes = diff_source_abi(
            _surface(_spell(old, style, _ABC)), _surface(_spell(new, style, new_names))
        )
        assert {c.kind for c in changes} == _oracle(old, new), new


def test_the_two_kinds_carry_the_meaning_of_the_edit() -> None:
    assert K.DEFAULT_ARGUMENT_CHANGED in COMPATIBLE_KINDS
    assert K.PARAM_DEFAULT_VALUE_REMOVED in API_BREAK_KINDS


def test_the_domain_covers_add_change_remove_and_rename() -> None:
    """Vacuity guard: each outcome of the oracle occurs in the domain."""
    seen = {
        frozenset(_oracle(old, new))
        for old, new in itertools.product(_DEFAULT_LISTS, repeat=2)
    }
    assert frozenset() in seen
    assert frozenset({K.DEFAULT_ARGUMENT_CHANGED}) in seen
    assert frozenset({K.PARAM_DEFAULT_VALUE_REMOVED}) in seen
    assert (
        frozenset({K.DEFAULT_ARGUMENT_CHANGED, K.PARAM_DEFAULT_VALUE_REMOVED}) in seen
    )


@pytest.mark.parametrize(
    "kind", [K.PARAM_DEFAULT_VALUE_REMOVED, K.DEFAULT_ARGUMENT_CHANGED]
)
def test_replay_default_findings_are_public_by_construction(kind: K) -> None:
    """Both replay default kinds keep the same contract recognition, so a
    removal is never downgraded to an unresolved surface (review, 2026-12-05).
    The header copy of the shared kind is placed like any header finding."""
    from abicheck.contract_evaluation import _is_trusted_by_construction
    from abicheck.model.change import Change

    replay = Change(
        kind=kind, symbol="f", description="", evidence_category="source_only"
    )
    assert _is_trusted_by_construction(replay)
    if kind is K.PARAM_DEFAULT_VALUE_REMOVED:
        assert not _is_trusted_by_construction(
            Change(kind=kind, symbol="_Z1fi", description="")
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", []),
        ("p0=1'000,p1=2", ["1'000", "2"]),
        ("p0=0x1'F", ["0x1'F"]),
        ("a=u8',',b=1", ["u8','", "1"]),  # a u8 char literal, not a separator
        ("a=x+u8',',b=1", ["x+u8','", "1"]),
        ("a=',',b=2", ["','", "2"]),  # a literal at the start of the value
        ('a="x\\",y",b=2', ['"x\\",y"', "2"]),  # an escaped quote in a string
        ("a=std::pair<int, int>(),b=3", ["std::pair<int, int>()", "3"]),
        ("a={1, {2, 3}},b=g(h(1, 2), 3)", ["{1, {2, 3}}", "g(h(1, 2), 3)"]),
        ("7", ["7"]),  # an unkeyed spelling is one value
    ],
)
def test_default_values_split_only_between_parameters(
    value: str, expected: list[str]
) -> None:
    """Hand-written spellings with their per-parameter defaults as the oracle."""
    from abicheck.buildsource.default_arguments import _default_values

    assert _default_values(value) == expected
