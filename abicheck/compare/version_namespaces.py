# SPDX-License-Identifier: Apache-2.0
"""Names that another version of the library answers to.

``namespace a { inline namespace v1 { struct S; } }`` that keeps ``v1`` as a
plain namespace and adds an inline ``v2`` removes no declaration, and ``a::S``
is ``a::v2::S`` from then on. A client that writes ``a::S`` needs the contract
it had, so each such name is compared with what it finds now.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from .name_equivalence import NameEquivalence

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from .declared_scopes import ScopeLookup

__all__ = ["VersionedNames"]


def _inside(name: str, declared: str) -> bool:
    return declared == name or declared.startswith(f"{name}::")


class VersionedNames:
    """The names two versions of a namespace both answer to.

    A new version exists to change a layout, so another layout alone breaks no
    source: a member behind the others, a private one or a virtual function
    leaves every use of the name alone. It is told apart from a contract that
    refuses one."""

    def __init__(
        self,
        old: ScopeLookup,
        new: ScopeLookup,
        snapshots: tuple[AbiSnapshot, AbiSnapshot],
    ) -> None:
        # An export of the old version is still there, whatever the name finds.
        self._source, self._whole = (
            NameEquivalence(
                old, new, frozenset(), snapshots, layout=layout, by_name=True
            )
            for layout in (False, True)
        )

    def differs(self, name: str) -> bool:
        """Whether the old *name*, or a member of it, now finds something that
        a use of the old one does not fit."""
        target = self._target(name)
        return target is not None and (
            self._other_type(self._source, name)
            or any(_differences(self._source, name, target))
        )

    def has_other_layout(self, name: str) -> bool:
        return self._target(name) is not None and self._other_type(self._whole, name)

    def agrees(self, name: str) -> bool:
        """Whether *name* finds one declaration, the same in every respect."""
        return (
            self._target(name) is not None
            and not self.differs(name)
            and not self.has_other_layout(name)
        )

    def _target(self, name: str) -> str | None:
        """What *name* finds; ``None`` when that is nothing or ambiguous, which
        is a finding about the lookup itself."""
        found = self._source.new.reached(name)
        return min(found) if len(found) == 1 else None

    @staticmethod
    def _other_type(sides: NameEquivalence, name: str) -> bool:
        return sides.old.defines_type(name) and sides.type_target(name) is None


def _differences(sides: NameEquivalence, name: str, target: str) -> Iterator[bool]:
    old, new = sides.old, sides.new

    def now(declared: str) -> str:
        return target + declared.removeprefix(name)

    for declared, functions in old.functions.items():
        if not _inside(name, declared):
            continue
        scopes = declared.rpartition("::")[0], now(declared).rpartition("::")[0]
        yield sides.gains_deleted_overload(declared, now(declared))
        for function in functions:
            # An implicit member follows from the class, compared as a type.
            if (
                function.is_deleted
                or function.is_compiler_generated
                or function.access.value == "private"
            ):
                continue
            yield not any(
                sides.same_function(function, candidate, *scopes)
                for candidate in new.functions.get(now(declared), ())
            )
    for declared, functions in new.functions.items():
        # A class derived from the old one does not implement it.
        if declared.startswith(f"{target}::"):
            before = old.functions.get(name + declared.removeprefix(target), ())
            yield any(f.is_pure_virtual for f in functions) and not any(
                f.is_pure_virtual for f in before
            )
    for declared, variables in old.variables.items():
        if _inside(name, declared):
            candidates = new.variables.get(now(declared), ())
            yield any(
                variable.access.value != "private"
                and not any(
                    sides.same_variable(declared, now(declared), variable, candidate)
                    for candidate in candidates
                )
                for variable in variables
            )
    for declared in old.constants:
        if _inside(name, declared):
            yield not sides.same_constant(declared, now(declared))
    if name in old.typedefs or name in old.template_aliases:
        if not old.defines_type(name):
            yield not sides.same_typedef(name, target)
    for declared in old.template_functions:
        if _inside(name, declared):
            yield not (
                now(declared) in new.template_functions
                and sides.same_template_function(declared, now(declared))
            )
    if name in old.concepts:
        yield sides.concept_target(name) is None
