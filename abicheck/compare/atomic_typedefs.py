# SPDX-License-Identifier: Apache-2.0
"""Typedefs of atomic types, for a side whose debug info has no ``_Atomic``.

Before DWARF 5, GCC describes the type an atomic one is made of and with it
drops every typedef on the way: ``typedef _Atomic(int) T; T *p;`` is written as
``int *p`` with no ``T`` anywhere. Clang keeps ``T`` as a typedef of ``int``. A
view that spells the type out in place of ``T`` reads the same from both.
"""

from __future__ import annotations

import re
from collections.abc import Container, Mapping
from dataclasses import dataclass, field

from ..model import AbiSnapshot
from ..model.atomic_spelling import without_atomics

__all__ = ["AtomicTypedefs"]

_CV = re.compile(r"^((?:const |volatile )*)(.*)$", re.S)
_REPEATED = re.compile(r"\b(const|volatile)(?: \1\b)+")


def _is_atomic(spelling: str) -> bool:
    """Whether *spelling* is an atomic type, not a pointer to one."""
    if spelling.startswith("_Atomic("):
        return spelling.endswith(")")
    return spelling.startswith("_Atomic ") and not re.search(r"[*\[(]", spelling)


@dataclass(frozen=True)
class AtomicTypedefs:
    """What each typedef of an atomic type stands for without ``_Atomic``."""

    targets: Mapping[str, str] = field(default_factory=dict)
    #: Typedefs only an atomic type may have been declared through.
    behind: frozenset[str] = frozenset()

    @classmethod
    def of(cls, *snaps: AbiSnapshot) -> list[AtomicTypedefs]:
        """One for each of *snaps*: what a typedef any of them calls atomic
        stands for in that snapshot, which may not know it is atomic, or in
        another where that snapshot does not say."""
        stores = [snap.declarations.typedefs for snap in snaps]
        atomic = {n for t in stores for n in t if _resolved(n, t, ()) is not None}
        found = []
        for typedefs in stores:
            known = {n: _resolved(n, typedefs, atomic) for n in atomic & set(typedefs)}
            own = {n: r for n, r in known.items() if r is not None}
            behind = frozenset(b for _, names in own.values() for b in names)
            targets = {n: target for n, (target, _) in own.items()}
            found.append(cls(targets, behind - atomic))
        # GCC's typedef may refer to itself: it names a type it does not state.
        stated = {n: t for one in found for n, t in one.targets.items()}
        return [cls({**stated, **one.targets}, one.behind) for one in found]

    def respell(self, spelling: str) -> str:
        """*spelling* as a producer with no word for ``_Atomic`` writes it."""
        for _ in range(8):  # a typedef's target may name another
            text = without_atomics(spelling)
            if self.targets:
                text = self._names.sub(lambda m: self.targets[m[0]], text)
                text = _REPEATED.sub(r"\1", text)
            if text == spelling:
                break
            spelling = text
        return spelling

    @property
    def _names(self) -> re.Pattern[str]:
        return re.compile(
            r"(?<![\w:])(?:" + "|".join(map(re.escape, self.targets)) + r")(?![\w:])"
        )


def _resolved(
    name: str, typedefs: Mapping[str, str], atomics: Container[str]
) -> tuple[str, set[str]] | None:
    """The type *name* is an atomic version of, and the typedefs it is reached
    through; ``None`` for a typedef of anything but an atomic type or one of
    *atomics*."""
    qualifiers, behind = "", set[str]()
    atomic = name in atomics
    while name in typedefs and name not in behind:
        behind.add(name)
        found = _CV.match(typedefs[name])
        assert found is not None  # every part is optional
        cv, name = found[1], found[2]
        if not atomic or name in atomics:
            qualifiers += cv
        if _is_atomic(name):
            atomic, name = True, without_atomics(name)
    return (qualifiers + name, behind) if atomic else None
