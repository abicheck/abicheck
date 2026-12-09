# SPDX-License-Identifier: Apache-2.0
"""Extension values restored onto records by qualified name."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..model.entities import (
    DirectBase,
    EmbeddedAggregate,
    EmbeddedAggregateMember,
    RecordType,
)
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "CXX_DESIGNATOR_ORDERS",
    "CXX_DIRECT_BASES",
    "EMBEDDED_AGGREGATES",
    "RECORD_EXTENSION_FIELDS",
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


def _embedded_aggregates(value: Any) -> dict[str, dict[str, EmbeddedAggregate]]:
    if not isinstance(value, dict):
        raise TypeError("expected record names mapped to embedded aggregate fields")
    records = {}
    for record, fields in value.items():
        if not isinstance(record, str) or not isinstance(fields, dict):
            raise TypeError("invalid record with embedded aggregate fields")
        decoded = {}
        for field, aggregate in fields.items():
            if (
                not isinstance(field, str)
                or not field
                or not isinstance(aggregate, (tuple, list))
                or len(aggregate) != 2
                or aggregate[0] not in ("struct", "union")
                or not isinstance(aggregate[1], (tuple, list))
            ):
                raise TypeError("invalid embedded aggregate field")
            members = []
            for row in aggregate[1]:
                if (
                    not isinstance(row, (tuple, list))
                    or len(row) != 3
                    or not isinstance(row[0], str)
                    or not row[0]
                    or not isinstance(row[1], str)
                    or not row[1]
                    or (row[2] is not None and (type(row[2]) is not int or row[2] < 0))
                ):
                    raise TypeError("invalid embedded aggregate member")
                members.append(EmbeddedAggregateMember(*row))
            if not members or len({member.name for member in members}) != len(members):
                raise TypeError("embedded aggregate members must be named and unique")
            decoded[field] = EmbeddedAggregate(aggregate[0], tuple(members))
        records[record] = decoded
    return records


EMBEDDED_AGGREGATES: ExtensionFact[dict[str, dict[str, EmbeddedAggregate]]] = (
    ExtensionFact(
        name="abicheck.embedded_aggregates",
        section="declarations",
        semantics=ReaderSemantics.OPTIONAL,
        absent_reads_as="declarator-owned aggregate members were not recorded",
        owner="ADR-062",
        encode=_embedded_aggregates,
        decode=_embedded_aggregates,
    )
)

RECORD_EXTENSION_FIELDS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("trivial_for_calls", RECORD_CALL_TRAITS),
    ("cxx_designator_order", CXX_DESIGNATOR_ORDERS),
    ("cxx_direct_bases_fact", CXX_DIRECT_BASES),
    ("embedded_aggregates", EMBEDDED_AGGREGATES),
)
