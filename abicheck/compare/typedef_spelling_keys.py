# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Which typedef keys a spelling resolves to, read from a snapshot's maps.

``AbiSnapshot.declarations.typedefs`` is keyed by the bare alias, which
collapses two classes' colliding member aliases (``Foo::value_type`` and
``Bar::value_type``) onto one key and keeps only the last target.
``typedefs_qualified`` (schema v25) keeps both, so resolution goes through it
whenever the snapshot carries it. A DWARF-built snapshot has no
``typedefs_qualified``: its plain map already holds scope-qualified keys, while
its signatures spell the alias bare, so those keys get the same ``::``-tail
lookup.

:func:`typedef_spelling_index` builds the lookup once per snapshot. Every
closure walk shares that one index (it rides on
:class:`~abicheck.compare.surface_graph.ReferencedIdentifiers`), so a spelling
costs a dict lookup rather than a scan of the whole qualified map.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    from ..model.entities import EnumType, RecordType
    from ..model.snapshot import AbiSnapshot

#: Elaborated-type keywords a C/C++ typedef target may spell its tag with.
_TAG_KEYWORDS = ("struct ", "union ", "enum ", "class ")
_WORDS = re.compile(r"\w+")
_QUALIFIERS = re.compile(r"\b(?:const|volatile)\b(?![^<]*>)")


class TypedefSpellingIndex(NamedTuple):
    """Spelling -> typedef key(s) lookup for one snapshot."""

    #: ``True`` when the snapshot carries ``typedefs_qualified`` (schema v25+).
    has_qualified: bool
    #: Qualified keys whose target is non-empty.
    qualified: frozenset[str]
    #: Bare ``::``-tail -> every qualified key with that tail, in map order.
    #: Taken from ``typedefs`` when the snapshot has no ``typedefs_qualified``.
    tails: dict[str, tuple[str, ...]]
    #: Bare keys of ``typedefs`` whose target is non-empty (legacy fallback).
    bare: frozenset[str]

    def keys_for(self, spelling: str) -> tuple[str, ...]:
        """Every typedef key *spelling* resolves to.

        With ``typedefs_qualified``: a qualified spelling matches its exact key,
        a bare one matches every qualified typedef whose ``::``-tail equals it.
        A spelling with no qualified match falls back to the ``typedefs`` dict.
        Without ``typedefs_qualified``, a bare spelling matches its own key in
        that dict and every scoped key with that tail. Callers follow *all*
        returned keys and treat more than one as ambiguous.
        """
        if self.has_qualified:
            keys: tuple[str, ...]
            if "::" in spelling:
                keys = (spelling,) if spelling in self.qualified else ()
            else:
                keys = self.tails.get(spelling, ())
            if keys:
                return keys
        own = (spelling,) if spelling in self.bare else ()
        return own if self.has_qualified else own + self.tails.get(spelling, ())


def typedef_target(snap: AbiSnapshot, key: str) -> str:
    """The target spelling of typedef *key*, read from the map that holds it.

    A key from :meth:`TypedefSpellingIndex.keys_for` is either a qualified
    key (``typedefs_qualified``) or, on a pre-v25 snapshot or an unqualified
    name, a bare key (``typedefs``). A qualified key is looked up in its own
    map so a colliding bare entry can never supply its target.
    """
    qualified = snap.declarations.typedefs_qualified
    if key in qualified:
        return qualified[key]
    return snap.declarations.typedefs.get(key, "")


def typedef_spelling_index(snap: AbiSnapshot) -> TypedefSpellingIndex:
    """Build the spelling index for *snap* in one pass over its maps."""
    declared = snap.declarations
    qualified = declared.typedefs_qualified
    tails: dict[str, list[str]] = {}
    for key, target in (qualified or declared.typedefs).items():
        if target and (qualified or "::" in key):
            tails.setdefault(key.rsplit("::", 1)[-1], []).append(key)
    return TypedefSpellingIndex(
        has_qualified=bool(qualified),
        qualified=frozenset(k for k, t in qualified.items() if t),
        tails={tail: tuple(keys) for tail, keys in tails.items()},
        bare=frozenset(k for k, t in declared.typedefs.items() if t),
    )


def resolves_to_unqualified_type(
    spelling: str, target: str, snap: AbiSnapshot, index: TypedefSpellingIndex
) -> bool:
    """Whether a spelling resolves to *target* through unambiguous typedefs."""
    seen: set[str] = set()
    while True:
        base = " ".join(
            word for word in spelling.split() if word not in {"const", "volatile"}
        )
        if base == target:
            return True
        keys = index.keys_for(base)
        if len(keys) != 1 or keys[0] in seen:
            return False
        seen.add(keys[0])
        spelling = typedef_target(snap, keys[0])


def const_levels(
    spelling: str, snap: AbiSnapshot, index: TypedefSpellingIndex
) -> frozenset[int | str] | None:
    """Where *spelling* says ``const``, also through the typedefs it names.

    Level 0 is the object itself and level 1 what it points to. ``None`` when
    the name of the object's own type is not resolved, or when its candidates
    disagree. A function type is not split into levels."""
    answers: set[frozenset[int | str] | None] = set()
    seen: dict[str, tuple[int, frozenset[int | str]]] = {}
    todo: list[tuple[str, int, frozenset[int | str]]] = [(spelling, 0, frozenset())]
    while todo:
        text, depth, levels = todo.pop()
        text = " ".join(text.split())
        # Template arguments describe another type.
        written = re.sub("<.*>", "<>", text)
        if "(" in written:
            answers.add(levels | {text} if "const" in _WORDS.findall(text) else levels)
            continue
        parts = written.replace("&", "").split("*")
        depth += len(parts) - 1
        levels |= {
            depth - at
            for at, part in enumerate(parts)
            if "const" in _WORDS.findall(part)
        }
        base = _QUALIFIERS.sub("", text if len(parts) == 1 else parts[0])
        base = " ".join(base.split()).removeprefix("::")
        keys = index.keys_for(base)
        if not keys and "::" in base and "<" not in base:
            # A namespace alias (``x::name``) is not in the maps: every typedef
            # with that last name is a candidate.
            keys = index.tails.get(base.rsplit("::", 1)[-1], ())
        for key in keys:
            if key not in seen:
                seen[key] = depth, levels
                todo.append((typedef_target(snap, key), depth, levels))
            elif seen[key] != (depth, levels):
                answers.add(None)
        if keys:
            continue
        unresolved = "<" in base or ("::" in base and not base.startswith("std::"))
        # A const object stays const whatever its type name stands for.
        answers.add(None if unresolved and not depth and 0 not in levels else levels)
    # Only a cycle leaves no answer: ``typedef struct s s;`` names a tag.
    return answers.pop() if len(answers) == 1 else (None if answers else frozenset())


def is_tag_self_alias(
    alias: str,
    target: str,
    record_by_name: dict[str, list[RecordType]],
    enum_by_name: dict[str, list[EnumType]],
) -> bool:
    """Whether typedef *alias* -> *target* names the alias's own single tag.

    True only when the target, with an optional elaborated-type keyword
    removed, is spelled exactly *alias* **and** exactly one record/enum is
    indexed under that name -- so the alias and the tag cannot resolve to
    two different nodes. Any other shape stays ambiguous.
    """
    spelled = " ".join(target.split())
    for keyword in _TAG_KEYWORDS:
        if spelled.startswith(keyword):
            spelled = spelled[len(keyword) :].strip()
            break
    if spelled != alias:
        return False
    return len(record_by_name.get(alias, ())) + len(enum_by_name.get(alias, ())) == 1
