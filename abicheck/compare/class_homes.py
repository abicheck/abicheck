# SPDX-License-Identifier: Apache-2.0
"""The full names of classes that a producer spells without a namespace.

CastXML names the inline namespace of a class only when a function of the class
shows it, so one class can be ``v1::Base`` in one release and ``Base`` in the
next. The source names say which classes each inline namespace holds. A class
that did move has another type information object, and stays another class here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model import source_name_table as keys

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["ClassHomes"]


class _Side:
    def __init__(self, snapshot: AbiSnapshot) -> None:
        table = snapshot.cxx_source_names or {}
        spell = keys.without_inline_namespaces(
            frozenset(keys.family_rows(table, keys.INLINE_NAMESPACE))
        )
        self._homes: dict[str, set[str]] = {}
        for space, held in keys.family_rows(table, keys.NAMESPACE_TYPES).items():
            for leaf in keys.decode_strings(held):
                full = f"{space}::{leaf}"
                self._homes.setdefault(spell(full), set()).add(full)
        self.classes = {t.qualified_name or t.name for t in snapshot.declarations.types}

    def full(self, name: str) -> str:
        """*name* with the inline namespaces its producer left out."""
        head, bracket, arguments = name.partition("<")
        parts = head.split("::")
        for n in range(len(parts), 0, -1):
            homes = self._homes.get("::".join(parts[:n]), set())
            if len(homes) == 1:
                rest = "".join(f"::{part}" for part in parts[n:])
                return next(iter(homes)) + rest + bracket + arguments
        return name


class ClassHomes:
    """Compares the classes of two releases by their full names."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._old, self._new = _Side(old), _Side(new)

    def one_class(self, before: str, after: str) -> bool:
        """Whether *before* and *after* name one class. Where a release has a
        class under each name, they are two."""
        names = {before, after}
        if len(names) == 2 and any(
            names <= side.classes for side in (self._old, self._new)
        ):
            return False
        return self._old.full(before) == self._new.full(after)
