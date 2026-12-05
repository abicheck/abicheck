# SPDX-License-Identifier: Apache-2.0
"""Extension values restored onto records by qualified name."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..model.entities import DirectBase, RecordType
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "CXX_DESIGNATOR_ORDERS",
    "CXX_DIRECT_BASES",
    "RECORD_CALL_TRAITS",
    "capture_record_values",
]


def capture_record_values(
    records: Iterable[RecordType], attribute: str
) -> dict[str, Any]:
    """Omit names shared by multiple record definitions."""
    values: dict[str, Any] = {}
    seen: set[str] = set()
    for record in records:
        key = record.qualified_name or record.name
        if key in seen:
            values.pop(key, None)
        else:
            value = getattr(record, attribute)
            if isinstance(value, Fact):
                value = value.value if value.is_present else None
            if value is not None:
                values[key] = value
        seen.add(key)
    return values


def _designator_orders(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(fields, (tuple, list))
        and len(fields) >= 2
        and all(isinstance(field, str) and field for field in fields)
        and len(set(fields)) == len(fields)
        for name, fields in value.items()
    ):
        raise TypeError(
            "expected aggregate names mapped to ordered direct member names"
        )
    return {name: tuple(fields) for name, fields in value.items()}


CXX_DESIGNATOR_ORDERS: ExtensionFact[dict[str, tuple[str, ...]]] = ExtensionFact(
    name="abicheck.cxx_designator_orders",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="C++ aggregate member order was not observed",
    owner="ADR-062",
    encode=_designator_orders,
    decode=_designator_orders,
)


def _record_call_traits(value: Any) -> dict[str, bool]:
    if not isinstance(value, dict) or not all(
        isinstance(k, str) and type(v) is bool for k, v in value.items()
    ):
        raise TypeError("expected record names mapped to call-triviality booleans")
    return value


RECORD_CALL_TRAITS: ExtensionFact[dict[str, bool]] = ExtensionFact(
    name="abicheck.record_call_traits",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="C++ call triviality was not recorded",
    owner="ADR-062",
    encode=_record_call_traits,
    decode=_record_call_traits,
)


def _direct_bases(value: Any) -> dict[str, tuple[DirectBase, ...]]:
    if not isinstance(value, dict) or not all(
        isinstance(name, str)
        and isinstance(bases, (tuple, list))
        and all(
            isinstance(row, (tuple, list))
            and len(row) == 3
            and isinstance(row[0], str)
            and row[0]
            and type(row[1]) is bool
            and isinstance(row[2], str)
            for row in bases
        )
        and len({row[0] for row in bases}) == len(bases)
        for name, bases in value.items()
    ):
        raise TypeError("expected record names mapped to ordered direct base rows")
    return {
        name: tuple(DirectBase(*base) for base in bases)
        for name, bases in value.items()
    }


CXX_DIRECT_BASES: ExtensionFact[dict[str, tuple[DirectBase, ...]]] = ExtensionFact(
    name="abicheck.cxx_direct_bases",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="canonical C++ direct bases were not observed",
    owner="ADR-062",
    encode=_direct_bases,
    decode=_direct_bases,
)
