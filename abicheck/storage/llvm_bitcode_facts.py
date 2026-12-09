# SPDX-License-Identifier: Apache-2.0
"""Storage codec for standalone LLVM bitcode ABI evidence."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from ..model.llvm_bitcode import (
    LlvmBitcodeModule,
    LlvmFunctionAbi,
    LlvmGlobalAbi,
    LlvmValueAbi,
)
from .extension_fact_types import ExtensionFact, ReaderSemantics


def _value_abi(row: Any) -> LlvmValueAbi:
    if (
        not isinstance(row, (list, tuple))
        or len(row) != 2
        or not isinstance(row[0], str)
        or not isinstance(row[1], (list, tuple))
    ):
        raise TypeError("invalid LLVM ABI slot")
    attributes = {}
    for attr in row[1]:
        if (
            not isinstance(attr, (list, tuple))
            or len(attr) != 2
            or not isinstance(attr[0], str)
            or type(attr[1]) not in (int, str)
            or attr[0] in attributes
        ):
            raise TypeError("invalid LLVM ABI attribute")
        attributes[attr[0]] = attr[1]
    return LlvmValueAbi(row[0], tuple(sorted(attributes.items())))


def decode_llvm_bitcode(document: Any) -> LlvmBitcodeModule:
    if not isinstance(document, dict):
        raise TypeError("expected an LLVM module inventory")
    target, layout = document.get("target"), document.get("data_layout")
    definitions = document.get("definitions")
    version = document.get("reader_version")
    if (
        not isinstance(target, str)
        or not isinstance(layout, str)
        or not isinstance(definitions, dict)
    ):
        raise TypeError("invalid LLVM module target or definitions")
    if version is not None and (
        not isinstance(version, (list, tuple))
        or len(version) != 3
        or not all(type(x) is int and x >= 0 for x in version)
    ):
        raise TypeError("invalid LLVM reader version")
    functions = {}
    for name, row in definitions.items():
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(row, (list, tuple))
            or len(row) != 6
            or not isinstance(row[1], (list, tuple))
            or type(row[2]) is not bool
            or not all(type(x) is int and x >= 0 for x in row[3:])
        ):
            raise TypeError("invalid LLVM function ABI record")
        functions[name] = LlvmFunctionAbi(
            _value_abi(row[0]), tuple(map(_value_abi, row[1])), *row[2:]
        )
    return LlvmBitcodeModule(
        target,
        layout,
        functions,
        (version[0], version[1], version[2]) if version is not None else None,
        _global_objects(document.get("globals")),
    )


def _global_objects(data: Any) -> dict[str, LlvmGlobalAbi] | None:
    if data is None:
        return None
    if not isinstance(data, dict):
        raise TypeError("invalid LLVM global object inventory")
    objects = {}
    for name, row in data.items():
        if (
            not isinstance(name, str)
            or not name
            or not isinstance(row, (list, tuple))
            or len(row) != 7
            or not isinstance(row[0], str)
            or type(row[1]) is not bool
            or not all(type(value) is int and value >= 0 for value in row[2:])
        ):
            raise TypeError("invalid LLVM global object ABI record")
        objects[name] = LlvmGlobalAbi(*row)
    return objects


LLVM_BITCODE: ExtensionFact[LlvmBitcodeModule] = ExtensionFact(
    name="abicheck.llvm_bitcode",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="LLVM function definitions were not observed",
    owner="ADR-062",
    encode=asdict,
    decode=decode_llvm_bitcode,
)
