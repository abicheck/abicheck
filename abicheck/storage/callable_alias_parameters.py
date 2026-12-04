# SPDX-License-Identifier: Apache-2.0
"""The effective type of an alias-named callable parameter, by declaration slot."""

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from ..model.callback_noexcept import callable_pointer_type
from ..model.declarations import Function, Param
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "MEMBER_POINTER_OWNERS",
    "RESOLVED_MEMBER_POINTER_TYPES",
    "RESOLVED_MEMBER_POINTER_REFERENCES",
    "RESOLVED_CALLABLE_PARAMETERS",
    "CallableAliasTable",
    "capture_callable_parameters",
    "capture_member_pointer_owners",
    "capture_member_pointer_references",
    "capture_member_pointer_types",
    "restore_callable_parameters",
    "restore_member_pointer_owners",
    "restore_member_pointer_references",
    "restore_member_pointer_types",
]

CallableAliasTable = dict[str, list[str | None]]


def _validate_member_pointer_slots(value: Any) -> CallableAliasTable:
    if not isinstance(value, dict) or not all(
        isinstance(symbol, str)
        and isinstance(slots, list)
        and all(owner is None or isinstance(owner, str) and owner for owner in slots)
        for symbol, slots in value.items()
    ):
        raise TypeError("expected member pointer evidence by declaration slot")
    return value


def _validate(value: Any) -> CallableAliasTable:
    if not isinstance(value, dict) or not all(
        isinstance(symbol, str)
        and isinstance(slots, list)
        and all(
            slot is None
            or isinstance(slot, str)
            and callable_pointer_type(slot) == slot
            for slot in slots
        )
        for symbol, slots in value.items()
    ):
        raise TypeError("expected canonical callable alias types by declaration slot")
    return value


RESOLVED_CALLABLE_PARAMETERS: ExtensionFact[CallableAliasTable] = ExtensionFact(
    name="abicheck.resolved_callable_parameters",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the producer did not resolve callable alias parameters",
    owner="ADR-062",
    encode=_validate,
    decode=_validate,
)

MEMBER_POINTER_OWNERS: ExtensionFact[CallableAliasTable] = ExtensionFact(
    # Keep the original identifier so snapshots with method owners still load.
    name="abicheck.member_function_pointer_owners",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the producer did not resolve member pointer owners",
    owner="ADR-062",
    encode=_validate_member_pointer_slots,
    decode=_validate_member_pointer_slots,
)

RESOLVED_MEMBER_POINTER_REFERENCES: ExtensionFact[CallableAliasTable] = ExtensionFact(
    name="abicheck.resolved_member_pointer_references",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the producer did not resolve member pointer references",
    owner="ADR-062",
    encode=_validate_member_pointer_slots,
    decode=_validate_member_pointer_slots,
)

RESOLVED_MEMBER_POINTER_TYPES: ExtensionFact[CallableAliasTable] = ExtensionFact(
    # Retain the wire name introduced for by-value method pointers.
    name="abicheck.resolved_method_pointer_types",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="the producer did not resolve by-value member-pointer types",
    owner="ADR-062",
    encode=_validate_member_pointer_slots,
    decode=_validate_member_pointer_slots,
)


def _capture_member_pointer_slots(
    functions: Iterable[Function], value_of: Callable[[Param], str | None]
) -> CallableAliasTable:
    rows: CallableAliasTable = {}
    conflicts: set[str] = set()
    for fn in functions:
        if not fn.mangled:
            continue
        slots = [value_of(param) for param in fn.params]
        if rows.setdefault(fn.mangled, slots) != slots:
            conflicts.add(fn.mangled)
    return {
        symbol: slots
        for symbol, slots in rows.items()
        if any(slots) and symbol not in conflicts
    }


def capture_member_pointer_owners(functions: Iterable[Function]) -> CallableAliasTable:
    return _capture_member_pointer_slots(
        functions, lambda param: param.member_pointer_owner
    )


def capture_member_pointer_references(
    functions: Iterable[Function],
) -> CallableAliasTable:
    return _capture_member_pointer_slots(
        functions, lambda param: param.resolved_member_pointer_reference
    )


def capture_member_pointer_types(functions: Iterable[Function]) -> CallableAliasTable:
    return _capture_member_pointer_slots(
        functions, lambda param: param.resolved_member_pointer_type
    )


def restore_member_pointer_owners(
    functions: Iterable[Function], rows: Mapping[str, list[str | None]]
) -> None:
    for fn in functions:
        slots = rows.get(fn.mangled)
        if slots is not None and len(slots) == len(fn.params):
            for param, owner in zip(fn.params, slots, strict=True):
                param.member_pointer_owner = owner


def restore_member_pointer_references(
    functions: Iterable[Function], rows: Mapping[str, list[str | None]]
) -> None:
    for fn in functions:
        slots = rows.get(fn.mangled)
        if slots is not None and len(slots) == len(fn.params):
            for param, reference in zip(fn.params, slots, strict=True):
                param.resolved_member_pointer_reference = reference


def restore_member_pointer_types(
    functions: Iterable[Function], rows: Mapping[str, list[str | None]]
) -> None:
    for fn in functions:
        slots = rows.get(fn.mangled)
        if slots is not None and len(slots) == len(fn.params):
            for param, spelling in zip(fn.params, slots, strict=True):
                param.resolved_member_pointer_type = spelling


def capture_callable_parameters(functions: Iterable[Function]) -> CallableAliasTable:
    rows: CallableAliasTable = {}
    conflicts: set[str] = set()
    for fn in functions:
        slots = [param.resolved_callable_type for param in fn.params]
        if any(slots) and rows.setdefault(fn.mangled, slots) != slots:
            conflicts.add(fn.mangled)
    return {symbol: row for symbol, row in rows.items() if symbol not in conflicts}


def restore_callable_parameters(
    functions: Iterable[Function], rows: Mapping[str, list[str | None]]
) -> None:
    for fn in functions:
        slots = rows.get(fn.mangled)
        if slots is not None and len(slots) == len(fn.params):
            for param, effective in zip(fn.params, slots, strict=True):
                param.resolved_callable_type = effective
