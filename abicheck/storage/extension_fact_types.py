# SPDX-License-Identifier: Apache-2.0
"""Types and validation for ADR-062 section extension declarations."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Generic, TypeVar

from .dto import SECTION_SCHEMA_VERSIONS

__all__ = ["ExtensionFact", "ExtensionFactRegistry", "ReaderSemantics"]

T = TypeVar("T")

#: ``<namespace>.<name>``: lowercase dotted, at least one dot. A section kind
#: never contains a dot, so a fact name can never be read as one -- the two
#: share the ``must_understand`` namespace (D14).
_NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_OWNER = re.compile(r"^ADR-\d{3}\b")
_IDENTITY_SECTION = "provenance"


class ReaderSemantics(StrEnum):
    """What a reader that does not know the fact does when it meets it."""

    OPTIONAL = "optional"
    SECTION_MUST_UNDERSTAND = "section_must_understand"
    DOCUMENT_MUST_UNDERSTAND = "document_must_understand"


@dataclass(frozen=True, eq=False)
class ExtensionFact(Generic[T]):
    """One optional fact stored in its section header's ``extensions`` map.

    *encode* turns the runtime value into canonical JSON (D5); *decode* is
    its inverse and raises ``TypeError``/``ValueError`` on a malformed
    stored value. *absent_reads_as* states, for a reviewer, what a reader
    concludes when the fact is missing -- the claim that makes the fact
    extension-eligible. *owner* names the deciding ADR.
    """

    name: str
    section: str
    semantics: ReaderSemantics
    absent_reads_as: str
    owner: str
    encode: Callable[[T], Any]
    decode: Callable[[Any], T]
    must_understand_when: Callable[[T], bool] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not _NAME.match(self.name):
            raise ValueError(
                f"extension fact name {self.name!r} must be a lowercase dotted "
                "'<namespace>.<name>' (it shares must_understand with section kinds)"
            )
        if (
            not isinstance(self.section, str)
            or self.section not in SECTION_SCHEMA_VERSIONS
        ):
            raise ValueError(
                f"extension fact {self.name!r}: unknown section {self.section!r}"
            )
        if not isinstance(self.semantics, ReaderSemantics):
            raise TypeError(
                f"extension fact {self.name!r}: semantics must be a ReaderSemantics"
            )
        if (
            self.semantics is ReaderSemantics.SECTION_MUST_UNDERSTAND
            and self.section == _IDENTITY_SECTION
        ):
            raise ValueError(
                f"extension fact {self.name!r}: blocking the identity section "
                "refuses the document; declare DOCUMENT_MUST_UNDERSTAND instead"
            )
        if (
            not isinstance(self.absent_reads_as, str)
            or not self.absent_reads_as.strip()
        ):
            raise ValueError(
                f"extension fact {self.name!r} must state what its absence reads as"
            )
        if not isinstance(self.owner, str) or not _OWNER.match(self.owner):
            raise ValueError(
                f"extension fact {self.name!r}: owner {self.owner!r} must name an ADR"
            )
        if not callable(self.encode) or not callable(self.decode):
            raise TypeError(
                f"extension fact {self.name!r}: encode/decode must be callable"
            )
        if self.must_understand_when is not None:
            if self.semantics is ReaderSemantics.OPTIONAL:
                raise ValueError(
                    f"extension fact {self.name!r}: must_understand_when needs "
                    "a must-understand semantics"
                )
            if not callable(self.must_understand_when):
                raise TypeError(
                    f"extension fact {self.name!r}: must_understand_when must be callable"
                )

    def needs_understanding(self, value: T) -> bool:
        """Whether writing *value* must name this fact in ``must_understand``."""
        if self.semantics is ReaderSemantics.OPTIONAL:
            return False
        if self.must_understand_when is None:
            return True
        decision = self.must_understand_when(value)
        if not isinstance(decision, bool):
            raise TypeError(
                f"extension fact {self.name!r}: must_understand_when returned "
                f"{type(decision).__name__}, not bool"
            )
        return decision


class ExtensionFactRegistry:
    """An immutable set of :class:`ExtensionFact` declarations keyed by name."""

    __slots__ = ("_facts",)

    def __init__(self, facts: Iterable[ExtensionFact[Any]] = ()) -> None:
        if isinstance(facts, (str, bytes)) or not isinstance(facts, Iterable):
            raise TypeError("an extension fact registry takes an iterable of facts")
        table: dict[str, ExtensionFact[Any]] = {}
        for fact in facts:
            if not isinstance(fact, ExtensionFact):
                raise TypeError(f"not an ExtensionFact: {fact!r}")
            if fact.name in table:
                raise ValueError(f"extension fact {fact.name!r} is declared twice")
            table[fact.name] = fact
        self._facts = table

    def __contains__(self, fact: object) -> bool:
        return isinstance(fact, ExtensionFact) and self._facts.get(fact.name) is fact

    def __iter__(self) -> Iterator[ExtensionFact[Any]]:
        return iter(self._facts[name] for name in sorted(self._facts))

    def __len__(self) -> int:
        return len(self._facts)

    def names(self) -> frozenset[str]:
        return frozenset(self._facts)

    def extended(self, *facts: ExtensionFact[Any]) -> ExtensionFactRegistry:
        """A registry holding this one's facts plus *facts* (a newer build's)."""
        return ExtensionFactRegistry((*self._facts.values(), *facts))
