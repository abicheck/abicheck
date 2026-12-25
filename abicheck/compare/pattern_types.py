# SPDX-License-Identifier: Apache-2.0
"""Whether two spellings in a template pattern name one type.

A template that nothing instantiates has no resolved type anywhere: the rows
hold what the header says. ``num *`` with ``typedef int num;`` is ``int *``, so
a pattern respelled through an alias is the same pattern. Each side's own
typedefs decide what its names mean.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Set
from dataclasses import dataclass

from ..model import source_name_table as keys
from ..name_classification import canonicalize_type_name

__all__ = ["PatternTypes"]

_NAME = re.compile(r"(?<![\w:])[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*(?![\w:])")
#: A target that means the same wherever its alias's name stands.
_PLAIN = re.compile(r"[\w:<>, ]+")
_QUALIFIED_BEFORE = re.compile(r"\b(?:const|volatile)\s*$")
_MAX_CHAIN = 16


@dataclass(frozen=True)
class PatternTypes:
    """The aliases and types one side's patterns can name."""

    typedefs: Mapping[str, str]
    types: Set[str]
    table: Mapping[str, str]

    def _target(self, name: str, scope: str) -> str | None:
        """What *name* is an alias of, looked up from *scope* outwards."""
        while True:
            full = f"{scope}::{name}" if scope else name
            if full in self.typedefs:
                target = self.typedefs[full]
                return target if target != name else None
            if full in self.types or keys.TEMPLATE_CLASS + full in self.table:
                return None
            if not scope:
                return None
            scope = scope.rpartition("::")[0]

    def names(self, text: str, scope: str) -> dict[str, str]:
        """Each alias *text* names, and its target."""
        found = {}
        for name in set(_NAME.findall(text)):
            target = self._target(name, scope)
            if target is not None:
                found[name] = target
        return found

    def expand(self, text: str, scope: str, kept: Set[str]) -> str:
        """*text* with its aliases replaced by their targets; a name in *kept*,
        and one whose target does not fit in its place, stays."""
        for _ in range(_MAX_CHAIN):
            targets = self.names(text, scope)

            def put(match: re.Match[str], targets: dict[str, str] = targets) -> str:
                name = match.group()
                target = targets.get(name)
                if target is None or name in kept:
                    return name
                if _PLAIN.fullmatch(target):
                    return target
                # ``const PI`` is ``int *const``; a function or an array target
                # wraps around whatever follows the name.
                before = match.string[: match.start()]
                fits = target.rstrip().endswith(("*", "&")) and "(" not in target
                return target if fits and not _QUALIFIED_BEFORE.search(before) else name

            after = _NAME.sub(put, text)
            if after == text:
                break
            text = after
        return text

    def same(self, before: str, new: PatternTypes, after: str, scope: str) -> bool:
        """Whether *before* here and *after* on the *new* side are one type."""
        if before == after:
            return True
        # A name both texts use, known as an alias on one side only, was
        # retargeted or lost: only its own finding can say what it is now.
        shared = set(_NAME.findall(before)) & set(_NAME.findall(after))
        aliases = self.names(before, scope).keys() ^ new.names(after, scope).keys()
        kept = shared & aliases
        old_text = self.expand(before, scope, kept)
        new_text = new.expand(after, scope, kept)
        return _compact(old_text) == _compact(new_text)


def _compact(text: str) -> str:
    text = canonicalize_type_name(re.sub(r"\s*([*&,<>()\[\]])\s*", r"\1", text))
    return re.sub(r"\s*([*&,<>()\[\]])\s*", r"\1", text)
