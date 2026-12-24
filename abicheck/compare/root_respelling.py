# SPDX-License-Identifier: Apache-2.0
"""A template record whose arguments are typedefs, as a signature spells it.

A header writes ``vec<float, native_abi>``. A mangled name holds what the alias
stood for in that build: ``vec<float, fixed<8>>``, then ``vec<float, fixed<16>>``.
A finding about the record and one about a function that takes it then share no
text, although the function changed only through the record.

The two are linked when each side's own typedefs turn the record's name into
what that side's signature says. An alias that is unknown or ambiguous, or that
kept its target, links nothing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from difflib import SequenceMatcher

from ..model.name_heuristics import NameHeuristicEffect, register_name_heuristic
from ..model.snapshot import AbiSnapshot
from .typedef_spelling_keys import (
    TypedefSpellingIndex,
    typedef_spelling_index,
    typedef_target,
)

_NAME = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
#: A side's pattern, and which of its names the other side's root has too.
_Form = tuple[re.Pattern[str], tuple[int, ...]]


class RootRespellings:
    """What template roots are called once each side's aliases are resolved."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._sides = old, new
        self._indexes: tuple[TypedefSpellingIndex, TypedefSpellingIndex] | None = None
        self._patterns: dict[str, tuple[_Form, _Form] | None] = {}

    def explains(self, root: str, old_value: str, new_value: str) -> bool:
        """Whether *root*'s moved aliases are all that differs between the two."""
        patterns = self._forms(root)
        if patterns is None:
            return False
        matched: bool = RESOLVED_ROOT_SPELLING.matches(
            (old_value, new_value), patterns=patterns
        )
        return matched

    def _forms(self, root: str) -> tuple[_Form, _Form] | None:
        if root not in self._patterns:
            self._patterns[root] = self._build(root)
        return self._patterns[root]

    def _build(self, root: str) -> tuple[_Form, _Form] | None:
        head, bracket, arguments = root.partition("<")
        if not bracket or not _NAME.search(arguments):
            return None
        if self._indexes is None:
            old, new = self._sides
            self._indexes = typedef_spelling_index(old), typedef_spelling_index(new)
        before, after = (
            head + bracket + _resolved(arguments, snap, index)
            for snap, index in zip(self._sides, self._indexes, strict=True)
        )
        if before == after:
            return None
        blocks = SequenceMatcher(
            None, _NAME.findall(before), _NAME.findall(after), autojunk=False
        ).get_matching_blocks()
        return (
            (_pattern(before), tuple(b.a + i for b in blocks for i in range(b.size))),
            (_pattern(after), tuple(b.b + i for b in blocks for i in range(b.size))),
        )


def _resolved(text: str, snap: AbiSnapshot, index: TypedefSpellingIndex) -> str:
    """*text* with every name that is one known alias replaced by its target."""

    def target(name: str, seen: frozenset[str]) -> str:
        keys = index.keys_for(name)
        if len(keys) != 1 or keys[0] in seen:
            return name
        inside = seen | {keys[0]}
        return _NAME.sub(
            lambda m: target(m.group(), inside), typedef_target(snap, keys[0])
        )

    return _NAME.sub(lambda m: target(m.group(), frozenset()), text)


def _pattern(spelling: str) -> re.Pattern[str]:
    """*spelling* with free spacing. A typedef target may omit a name's scope.

    Each name is preceded by a group holding the outer scopes the text adds.
    """
    parts = [
        rf"(?<![\w:])((?:\w+::)*){re.escape(t)}(?!\w)"
        if _NAME.fullmatch(t)
        else re.escape(t)
        for t in re.findall(rf"{_NAME.pattern}|\S", spelling)
    ]
    return re.compile(r"\s*".join(parts))


def _differ_only_there(
    values: tuple[str, str], *, patterns: tuple[_Form, _Form]
) -> bool:
    """Whether each side names its pattern, and nothing else differs.

    The outer scopes of a name that both sides have are part of what may
    differ: ``a::R`` that became ``b::a::R`` is another type.
    """

    def marker(shared: tuple[int, ...]) -> Callable[[re.Match[str]], str]:
        return lambda m: "\0".join(["", *(m[i + 1] for i in shared), ""])

    (old, seen_old), (new, seen_new) = (
        pattern.subn(marker(shared), text)
        for (pattern, shared), text in zip(patterns, values, strict=True)
    )
    return bool(seen_old and seen_new) and old == new


RESOLVED_ROOT_SPELLING = register_name_heuristic(
    "resolved_root_spelling",
    owner=__name__,
    effect=NameHeuristicEffect.LOWER_CONFIDENCE,
    description=(
        "a signature that spells a changed template record through the targets "
        "of its typedef arguments is folded into that record's change"
    ),
    matcher=_differ_only_there,
    helpers=(_pattern,),
    patterns=(_NAME,),
)
