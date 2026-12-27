# SPDX-License-Identifier: Apache-2.0
"""Decode optional subprogram and variable inventories in the debug section."""

from __future__ import annotations

from typing import Any

from ..model.dwarf_facts import (
    DwarfFunctionSignature,
    DwarfParameterSignature,
    DwarfVariableSignature,
)
from .fact_decode import abi_fundamental_from_json, decode_fact

__all__ = ["decode_dwarf_function_signatures", "decode_dwarf_variable_signatures"]


def decode_dwarf_function_signatures(
    raw: Any,
) -> dict[str, DwarfFunctionSignature] | None:
    if not isinstance(raw, dict):
        return None
    signatures = {}
    for symbol, dwarf_function_signature in raw.items():
        entry = dwarf_function_signature
        if not isinstance(symbol, str) or not symbol or not isinstance(entry, dict):
            continue
        name, return_type = entry.get("name"), entry.get("return_type")
        depth, parameters = entry.get("return_pointer_depth"), entry.get("params")
        variadic = entry.get("is_variadic")
        virtual = entry.get("is_virtual", False)
        if (
            not isinstance(name, str)
            or not isinstance(return_type, str)
            or type(depth) is not int
            or depth < 0
            or not isinstance(parameters, list)
            or (variadic is not None and type(variadic) is not bool)
            or type(virtual) is not bool
        ):
            continue
        slots = []
        for dwarf_parameter_signature in parameters:
            param = dwarf_parameter_signature
            if not isinstance(param, dict):
                break
            label, spelling, pointer_depth = (
                param.get("name"),
                param.get("type_name"),
                param.get("pointer_depth"),
            )
            if (
                not isinstance(label, str)
                or not isinstance(spelling, str)
                or type(pointer_depth) is not int
                or pointer_depth < 0
            ):
                break
            abi = decode_fact(
                dwarf_parameter_signature.get("type_abi_fact"),
                0,
                value_decoder=abi_fundamental_from_json,
            )
            record = param.get("record_by_value")
            slots.append(
                DwarfParameterSignature(
                    label,
                    spelling,
                    pointer_depth,
                    abi,
                    record
                    if isinstance(record, str) and record and not pointer_depth
                    else None,
                    _spelling(param.get("resolved_type")),
                )
            )
        else:
            return_abi = decode_fact(
                dwarf_function_signature.get("return_type_abi_fact"),
                0,
                value_decoder=abi_fundamental_from_json,
            )
            signatures[symbol] = DwarfFunctionSignature(
                name,
                return_type,
                depth,
                tuple(slots),
                variadic,
                virtual,
                return_abi,
                _spelling(entry.get("resolved_return_type")),
            )
    return signatures


def _spelling(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _alignment_bits(value: Any) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError("invalid declared alignment")
    return value


def decode_dwarf_variable_signatures(
    raw: Any,
) -> dict[str, DwarfVariableSignature] | None:
    if not isinstance(raw, dict):
        return None
    signatures = {}
    for symbol, dwarf_variable_signature in raw.items():
        if (
            not isinstance(symbol, str)
            or not symbol
            or not isinstance(dwarf_variable_signature, dict)
        ):
            continue
        name, type_name, is_const = (
            dwarf_variable_signature.get("name"),
            dwarf_variable_signature.get("type_name"),
            dwarf_variable_signature.get("is_const"),
        )
        if (
            not isinstance(name, str)
            or not isinstance(type_name, str)
            or type(is_const) is not bool
        ):
            continue
        try:
            alignment = decode_fact(
                dwarf_variable_signature.get("alignment_bits_fact"),
                0,
                value_decoder=_alignment_bits,
            )
            abi = decode_fact(
                dwarf_variable_signature.get("type_abi_fact"),
                0,
                value_decoder=abi_fundamental_from_json,
            )
        except (KeyError, TypeError, ValueError):
            continue
        signatures[symbol] = DwarfVariableSignature(
            name,
            type_name,
            is_const,
            alignment,
            abi,
            _spelling(dwarf_variable_signature.get("resolved_type")),
        )
    return signatures
