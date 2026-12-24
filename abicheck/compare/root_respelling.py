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
from collections.abc import Iterable

from ..model.snapshot import AbiSnapshot
from .typedef_spelling_keys import (
    TypedefSpellingIndex,
    typedef_spelling_index,
    typedef_target,
)

_NAME = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
_TOKEN = re.compile(rf"{_NAME.pattern}|\S")


class RootRespellings:
    """What template roots are called once each side's aliases are resolved."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._sides = old, new
        self._indexes: tuple[TypedefSpellingIndex, TypedefSpellingIndex] | None = None
        self._patterns: dict[str, tuple[re.Pattern[str], re.Pattern[str]] | None] = {}

    def explains(self, root: str, old_value: str, new_value: str) -> bool:
        """Whether *root*'s moved aliases are all that differs between the two."""
        patterns = self._forms(root)
        if patterns is None:
            return False
        (old, seen_old), (new, seen_new) = (
            pattern.subn("\0", text)
            for pattern, text in zip(patterns, (old_value, new_value), strict=True)
        )
        return bool(seen_old and seen_new) and old == new

    def _forms(self, root: str) -> tuple[re.Pattern[str], re.Pattern[str]] | None:
        if root not in self._patterns:
            self._patterns[root] = self._build(root)
        return self._patterns[root]

    def _build(self, root: str) -> tuple[re.Pattern[str], re.Pattern[str]] | None:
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
        return None if before == after else (_pattern(before), _pattern(after))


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
    """*spelling* with free spacing. A typedef target may omit a name's scope."""
    tokens: Iterable[str] = _TOKEN.findall(spelling)
    parts = [
        rf"(?<![\w:])(?:\w+::)*{re.escape(t)}(?!\w)"
        if _NAME.fullmatch(t)
        else re.escape(t)
        for t in tokens
    ]
    return re.compile(r"\s*".join(parts))
