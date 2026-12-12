# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Named finding-signature matchers for knowledge-pack cause attribution (ADR-098 D5).

A ``finding_signature`` rule names a *shape*: a pattern over findings the
comparison already recorded. Recognising the pattern is code, because a data
table cannot express it; the rule carries the witness, the consumer outcome
and the remedy. Each matcher returns one group per cause instance, each group
the recorded changes that instance explains, anchor first.

Pure over its input: no finding is created, removed or changed here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .glibcxx_dual_abi import normalize_dual_abi_spelling

Matcher = Callable[[Sequence[Change]], list[list[Change]]]


def _demangled(symbols: list[str]) -> Mapping[str, str]:
    from ..demangle import demangle_batch

    return demangle_batch(symbols) if symbols else {}


def _flips_cxx11_tag(c: Change) -> bool:
    def tags(v: object) -> set[str]:
        return {t.strip() for t in str(v or "").split(",")}

    return ("cxx11" in tags(c.old_value)) != ("cxx11" in tags(c.new_value))


def match_glibcxx_dual_abi(recorded: Sequence[Change]) -> list[list[Change]]:
    """Each ``GLIBCXX_DUAL_ABI_CHANGED`` with the findings its flip explains.

    The anchor's ``affected_symbols`` names the old exports, exported
    variables and public records the flip reaches. A recorded change is
    explained when its symbol is one of them, or when its demangled spelling
    is one of their twins under the other ABI (the added side of a re-mangled
    export, which the anchor does not list). Two findings name the flip
    itself and need no symbol match: the churn heuristic's
    ``GLIBCXX_DUAL_ABI_FLIP_DETECTED`` and an ``ABI_TAG_CHANGED`` that gains
    or loses ``cxx11``, the tag the flip adds or removes.
    """
    anchors = [c for c in recorded if c.kind is ChangeKind.GLIBCXX_DUAL_ABI_CHANGED]
    if not anchors:
        return []
    others = [c for c in recorded if c.kind is not ChangeKind.GLIBCXX_DUAL_ABI_CHANGED]
    affected = sorted({s for a in anchors for s in a.affected_symbols or ()})
    names = _demangled(sorted({*affected, *(c.symbol for c in others)}))
    groups: list[list[Change]] = []
    for anchor in anchors:
        direct = set(anchor.affected_symbols or ())
        twins = {normalize_dual_abi_spelling(names[s]) for s in direct if s in names}
        explained = [
            c
            for c in others
            if c.kind is ChangeKind.GLIBCXX_DUAL_ABI_FLIP_DETECTED
            or (c.kind is ChangeKind.ABI_TAG_CHANGED and _flips_cxx11_tag(c))
            or c.symbol in direct
            or (
                c.symbol in names
                and normalize_dual_abi_spelling(names[c.symbol]) in twins
            )
        ]
        groups.append([anchor, *explained])
    return groups


#: The findings a lost export of a still-declared entity produces.
_UNEXPORTED = frozenset(
    {ChangeKind.FUNC_VISIBILITY_CHANGED, ChangeKind.VAR_VISIBILITY_CHANGED}
)
#: Findings about the same symbol that the lost export also explains.
_UNEXPORTED_COMPANIONS = frozenset(
    {
        ChangeKind.PUBLIC_NOT_EXPORTED,
        ChangeKind.FUNC_REMOVED_ELF_ONLY,
        ChangeKind.VAR_REMOVED_ELF_ONLY,
    }
)
#: How many declared entities must lose their export together. One hidden
#: function is an ordinary deliberate change; a default-visibility switch
#: hides every entity without an explicit export attribute at once.
MIN_UNEXPORTED = 2


def match_default_visibility_hidden(
    recorded: Sequence[Change],
) -> list[list[Change]]:
    """The declared entities that lost their export together, as one group.

    Each such finding says the declaration is still there but the binary no
    longer exports it: the definition was compiled hidden. When at least
    :data:`MIN_UNEXPORTED` distinct symbols do so in one comparison, the
    group also takes the findings on those symbols that the lost export
    explains. The first symbol in sorted order anchors the group.
    """
    hidden = sorted(
        (c for c in recorded if c.kind in _UNEXPORTED), key=lambda c: c.symbol
    )
    symbols = {c.symbol for c in hidden}
    if len(symbols) < MIN_UNEXPORTED:
        return []
    companions = [
        c for c in recorded if c.kind in _UNEXPORTED_COMPANIONS and c.symbol in symbols
    ]
    return [[*hidden, *companions]]


#: Every shape a ``finding_signature`` rule may name. The pack validator
#: refuses a rule naming any other.
SHAPES: Mapping[str, Matcher] = {
    "glibcxx_dual_abi": match_glibcxx_dual_abi,
    "default_visibility_hidden": match_default_visibility_hidden,
}
