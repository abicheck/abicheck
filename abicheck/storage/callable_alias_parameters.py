# SPDX-License-Identifier: Apache-2.0
"""The effective type of an alias-named callable parameter, by declaration slot."""

from collections.abc import Iterable, Mapping
from typing import Any

from ..model.callback_noexcept import callable_pointer_type
from ..model.declarations import Function
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "RESOLVED_CALLABLE_PARAMETERS",
    "CallableAliasTable",
    "capture_callable_parameters",
    "restore_callable_parameters",
]

CallableAliasTable = dict[str, list[str | None]]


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
