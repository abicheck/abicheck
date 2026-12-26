# SPDX-License-Identifier: Apache-2.0
"""Compare the public header files of two releases and what each one brings.

A client names a file. When it is gone the client is rejected, although all of
its declarations may be there under another file; and a client that names one
header uses what that header includes. Neither shows in a comparison of
declarations. The two runs must have been given the same tree: with fewer than
half of the names in common, the names say nothing about each other.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from dataclasses import dataclass
from typing import NamedTuple

from ..detector_registry import registry
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.execution_cache import memoized_property
from ..model.public_macro_values import HEADER_FILE_PREFIX, REACHED_FILE_PREFIX

#: ``<cstdint>`` declares what ``<stdint.h>`` does.
_C_HEADERS = frozenset(
    "assert complex ctype errno fenv float inttypes iso646 limits locale math setjmp "
    "signal stdalign stdarg stdbool stddef stdint stdio stdlib string tgmath time "
    "uchar wchar wctype".split()
)


def _library_name(target: str) -> str:
    stem, suffix = posixpath.splitext(target)
    return "c" + stem if suffix == ".h" and stem in _C_HEADERS else target


class _Include(NamedTuple):
    target: str
    #: Under a test of the client's macros.
    conditional: bool


@dataclass(frozen=True)
class _Tree:
    """The public headers of one side, by the name a client includes."""

    given: Mapping[str, tuple[_Include, ...]]
    reached: Mapping[str, tuple[_Include, ...]]

    @classmethod
    def of(cls, inventory: Mapping[str, str] | None) -> _Tree:
        found: dict[str, dict[str, tuple[_Include, ...]]] = {
            HEADER_FILE_PREFIX: {},
            REACHED_FILE_PREFIX: {},
        }
        for key, value in (inventory or {}).items():
            owner, space, name = key.partition(" ")
            if owner + space in found:
                found[owner + space][name] = tuple(
                    _Include(target, mark == "?")
                    for _, mark, target in (
                        line.rpartition("?") for line in value.splitlines()
                    )
                )
        return cls(found[HEADER_FILE_PREFIX], found[REACHED_FILE_PREFIX])

    @memoized_property
    def files(self) -> dict[str, tuple[_Include, ...]]:
        return {**self.reached, **self.given}

    def resolve(self, header: str, target: str) -> str:
        """The public header *target* names in *header*, or the name as written
        when it is no header of the library."""
        beside = posixpath.normpath(posixpath.join(posixpath.dirname(header), target))
        return next(
            (name for name in (beside, target) if name in self.files),
            _library_name(target),
        )

    def brings(self, header: str) -> set[str]:
        """Every name *header* includes, itself or through a public header."""
        found: set[str] = set()
        todo = [header]
        while todo:
            at = todo.pop()
            for target, _ in self.files.get(at, ()):
                name = self.resolve(at, target)
                if name not in found:
                    found.add(name)
                    todo.append(name)
        return found


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    a = _Tree.of(old.public_macro_constants).files
    b = _Tree.of(new.public_macro_constants).files
    if not a or not b:
        return False, "requires the public header files of both sides"
    if 2 * len(a.keys() & b.keys()) < min(len(a), len(b)):
        return False, "the two sides name different header trees"
    return True, None


def _dropped(old: _Tree, new: _Tree, header: str) -> list[Change]:
    now = new.brings(header)
    lost: dict[ChangeKind, list[str]] = {}
    for target, conditional in old.files[header]:
        if conditional:
            continue
        name = old.resolve(header, target)
        if name in now or name == header:
            continue
        if name not in old.files:
            lost.setdefault(ChangeKind.FOREIGN_INCLUDE_REMOVED, []).append(target)
        elif name in new.given or name not in old.given:
            # A given header that is gone is a finding of its own.
            lost.setdefault(ChangeKind.PUBLIC_INCLUDE_REMOVED, []).append(target)
    return [
        Change(
            kind=kind,
            symbol=header,
            description=f"{header} no longer includes {', '.join(targets)}",
            old_value=", ".join(targets),
            new_value=None,
        )
        for kind, targets in lost.items()
    ]


@registry.detector("public_header_files", requires_support=_comparable)
def diff_public_header_files(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if not _comparable(old, new)[0]:
        return []
    before = _Tree.of(old.public_macro_constants)
    after = _Tree.of(new.public_macro_constants)
    changes = [
        Change(
            kind=ChangeKind.PUBLIC_HEADER_REMOVED,
            symbol=name,
            description=f"Public header removed: {name}",
            old_value=name,
        )
        for name in sorted(before.given.keys() - after.files.keys())
    ]
    changes += [
        Change(
            kind=ChangeKind.PUBLIC_HEADER_ADDED,
            symbol=name,
            description=f"Public header added: {name}",
            new_value=name,
        )
        for name in sorted(after.given.keys() - before.files.keys())
    ]
    for header in sorted(before.files.keys() & after.files.keys()):
        changes += _dropped(before, after, header)
    return changes
