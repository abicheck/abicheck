# SPDX-License-Identifier: Apache-2.0
"""Wire value validation for debug section extension facts."""

import re
from typing import Any

from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["char_encodings", "stack_protector_census"]

_STACK_PROTECTOR_LEVELS = frozenset(
    {"none", "explicit", "basic", "strong", "all", "unrecorded"}
)


def stack_protector_census(value: Any) -> dict[str, int]:
    if not isinstance(value, dict) or not value:
        raise TypeError("expected a non-empty {level: units} map")
    for level, units in value.items():
        if level not in _STACK_PROTECTOR_LEVELS:
            raise ValueError(f"unknown stack-protector level {level!r}")
        if isinstance(units, bool) or not isinstance(units, int) or units < 1:
            raise ValueError(f"stack-protector level {level!r}: bad count {units!r}")
    return dict(sorted(value.items()))


def char_encodings(value: Any) -> list[int]:
    if not isinstance(value, list) or not all(type(i) is int for i in value):
        raise ValueError(
            "plain_char_encodings requires a list of DWARF encoding numbers"
        )
    return sorted(set(value))


def _qualified_member_types(value: Any) -> list[list[Any]]:
    if not isinstance(value, list) or not all(
        isinstance(row, list)
        and len(row) == 4
        and isinstance(row[0], str)
        and all(type(n) is int and n >= 0 for n in row[1:3])
        and isinstance(row[3], str)
        and row[3]
        for row in value
    ):
        raise ValueError(
            "expected [record, variant index, member index, qualified type]"
        )
    slots = {(row[0], row[1], row[2]) for row in value}
    if len(slots) != len(value):
        raise ValueError("duplicate DWARF qualified member type")
    return value


DWARF_QUALIFIED_MEMBER_TYPES: ExtensionFact[list[list[Any]]] = ExtensionFact(
    name="abicheck.dwarf_qualified_member_types",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="DWARF member type qualification not collected",
    owner="ADR-062",
    encode=_qualified_member_types,
    decode=_qualified_member_types,
)


#: One place per slot; ``N parts`` is a vector split over several registers.
_VECTOR_PLACE = r"(?:ret|p\d+)@vector:(?:register|memory|unknown|[1-9]\d* parts)"
_VECTOR_PLACES = re.compile(rf"{_VECTOR_PLACE}(?:\|{_VECTOR_PLACE})*")


def _vector_places(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(places, str)
        and _VECTOR_PLACES.fullmatch(places)
        for name, places in value.items()
    ):
        raise ValueError("expected a {function: vector places} map")
    return dict(sorted(value.items()))


#: Where each function takes and returns its wide vectors
#: (``AdvancedDwarfMetadata.vector_places``). Not part of ``value_abi_traits``:
#: a reader that knows no such slot compares that string whole and would report
#: the slot itself as a change.
DWARF_VECTOR_PLACES: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.dwarf_vector_places",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the registers of wide vectors were not read and are not compared",
    owner="ADR-062",
    encode=_vector_places,
    decode=_vector_places,
)


def sysv_entry_carriers(value: Any) -> dict[str, str]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str) and register in ("rdi", "xmm0")
        for name, register in value.items()
    ):
        raise ValueError("expected a {C export: SysV entry register} map")
    return dict(sorted(value.items()))


DWARF_SYSV_ENTRY_CARRIERS: ExtensionFact[dict[str, str]] = ExtensionFact(
    name="abicheck.dwarf_sysv_entry_carriers",
    section="debug",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="aggregate entry registers were not read and are not compared",
    owner="ADR-062",
    encode=sysv_entry_carriers,
    decode=sysv_entry_carriers,
)
