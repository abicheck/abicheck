# SPDX-License-Identifier: Apache-2.0
"""Optional CastXML callback exception specifications by declaration and slot."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..model.callback_noexcept import (
    MEMBER_POINTER_SUFFIXES,
    direct_member_pointer_qualifiers,
)
from ..model.declarations import Function
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "CALLBACK_NOEXCEPT_SPECS",
    "MEMBER_POINTER_SPECS",
    "CallbackSpecs",
    "MemberPointerSpecs",
    "capture_callback_specs",
    "capture_member_pointer_specs",
    "restore_callback_specs",
    "restore_member_pointer_specs",
    "strip_callback_specs_from_payload",
]

CallbackSpecs = dict[str, list[bool | None]]
MemberPointerSpecs = dict[str, list[str | None]]


def _validate(value: Any) -> CallbackSpecs:
    if not isinstance(value, dict) or not all(
        isinstance(symbol, str)
        and isinstance(slots, list)
        and all(spec is None or type(spec) is bool for spec in slots)
        for symbol, slots in value.items()
    ):
        raise TypeError("expected callback exception specifications by function symbol")
    return value


CALLBACK_NOEXCEPT_SPECS: ExtensionFact[CallbackSpecs] = ExtensionFact(
    name="abicheck.callback_noexcept_specs",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no callback exception specification was observed by the CastXML join",
    owner="ADR-062",
    encode=_validate,
    decode=_validate,
)


def _validate_member_specs(value: Any) -> MemberPointerSpecs:
    if not isinstance(value, dict) or not all(
        isinstance(symbol, str)
        and isinstance(slots, list)
        and all(
            spec is None or isinstance(spec, str) and spec in MEMBER_POINTER_SUFFIXES
            for spec in slots
        )
        for symbol, slots in value.items()
    ):
        raise TypeError(
            "expected member function pointer qualifiers by function symbol"
        )
    return value


MEMBER_POINTER_SPECS: ExtensionFact[MemberPointerSpecs] = ExtensionFact(
    name="abicheck.member_pointer_specs",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="member function pointer qualifiers were not recovered by CastXML",
    owner="ADR-062",
    encode=_validate_member_specs,
    decode=_validate_member_specs,
)


def capture_callback_specs(functions: Iterable[Function]) -> CallbackSpecs:
    rows: CallbackSpecs = {}
    conflicts: set[str] = set()
    for fn in functions:
        specs = [
            p.type.endswith(" noexcept")
            if p.callback_noexcept_observed and "::*" not in p.type
            else None
            for p in fn.params
        ]
        if any(spec is not None for spec in specs):
            if rows.setdefault(fn.mangled, specs) != specs:
                conflicts.add(fn.mangled)
    return {symbol: row for symbol, row in rows.items() if symbol not in conflicts}


def capture_member_pointer_specs(functions: Iterable[Function]) -> MemberPointerSpecs:
    rows: MemberPointerSpecs = {}
    conflicts: set[str] = set()
    for fn in functions:
        specs: list[str | None] = []
        for param in fn.params:
            parsed = (
                direct_member_pointer_qualifiers(param.type)
                if param.callback_noexcept_observed and "::*" in param.type
                else None
            )
            specs.append(parsed[1] if parsed is not None else None)
        if (
            any(spec is not None for spec in specs)
            and rows.setdefault(fn.mangled, specs) != specs
        ):
            conflicts.add(fn.mangled)
    return {symbol: row for symbol, row in rows.items() if symbol not in conflicts}


def strip_callback_specs_from_payload(
    functions: Iterable[Function], payload: list[dict[str, Any]]
) -> None:
    """Readers that ignore the extension keep the original CastXML spelling."""
    for fn, record in zip(functions, payload, strict=True):
        for param, slot in zip(fn.params, record["params"], strict=True):
            if param.callback_noexcept_observed:
                member = (
                    direct_member_pointer_qualifiers(param.type)
                    if "::*" in param.type
                    else None
                )
                suffix = member[1] if member is not None else " noexcept"
                slot["type"] = param.type.removesuffix(suffix)


def restore_callback_specs(
    functions: Iterable[Function], rows: Mapping[str, list[bool | None]]
) -> None:
    for fn in functions:
        specs = rows.get(fn.mangled)
        if specs is not None and len(specs) == len(fn.params):
            for param, spec in zip(fn.params, specs, strict=True):
                param.callback_noexcept_observed = spec is not None
                if spec is True and not param.type.endswith(" noexcept"):
                    param.type += " noexcept"


def restore_member_pointer_specs(
    functions: Iterable[Function], rows: Mapping[str, list[str | None]]
) -> None:
    for fn in functions:
        specs = rows.get(fn.mangled)
        if specs is None or len(specs) != len(fn.params):
            continue
        for param, suffix in zip(fn.params, specs, strict=True):
            if suffix is not None:
                param.callback_noexcept_observed = True
                if not param.type.endswith(suffix):
                    param.type += suffix
