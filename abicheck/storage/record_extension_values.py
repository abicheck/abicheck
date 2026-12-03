# SPDX-License-Identifier: Apache-2.0
"""Extension values restored onto records by qualified name."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..model.entities import RecordType
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["CXX_DESIGNATOR_ORDERS", "capture_record_values"]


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
        elif (value := getattr(record, attribute)) is not None:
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
