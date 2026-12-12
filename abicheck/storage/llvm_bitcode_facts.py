# SPDX-License-Identifier: Apache-2.0
"""Storage codec for standalone LLVM bitcode ABI evidence."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from ..model.llvm_bitcode import (
    LlvmBitcodeModule,
    LlvmFunctionAbi,
    LlvmGlobalAbi,
    LlvmGlobalImports,
    LlvmObjectLayout,
    LlvmValueAbi,
)
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["LLVM_BITCODE", "decode_llvm_bitcode", "encode_llvm_bitcode"]


def _value_abi(row: Any, layout_entries: Any = ()) -> LlvmValueAbi:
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
    layouts = {}
    if not isinstance(layout_entries, (list, tuple)):
        raise TypeError("invalid LLVM ABI slot layouts")
    for entry in layout_entries:
        if not isinstance(entry, (list, tuple)) or len(entry) != 2:
            raise TypeError("invalid LLVM ABI slot layout entry")
        key, layout = entry
        if (
            not isinstance(key, str)
            or key in layouts
            or (key != "value" and not isinstance(attributes.get(key), str))
        ):
            raise TypeError("invalid LLVM ABI slot layout name")
        layouts[key] = _object_layout(layout)
    return LlvmValueAbi(
        row[0], tuple(sorted(attributes.items())), tuple(sorted(layouts.items()))
    )


def decode_llvm_bitcode(document: Any) -> LlvmBitcodeModule:
    if not isinstance(document, dict):
        raise TypeError("expected an LLVM module inventory")
    target, layout = document.get("target"), document.get("data_layout")
    version = document.get("reader_version")
    if not isinstance(target, str) or not isinstance(layout, str):
        raise TypeError("invalid LLVM module target or data layout")
    if version is not None and (
        not isinstance(version, (list, tuple))
        or len(version) != 3
        or not all(type(x) is int and x >= 0 for x in version)
    ):
        raise TypeError("invalid LLVM reader version")
    functions = _functions(
        document.get("definitions"), document.get("callable_layouts", {})
    )
    declarations, referenced = _declarations(document, functions)
    globals_by_name = _global_objects(document.get("globals"))
    initializers = _initializers(
        document, globals_by_name, ("integer_initializers", "literal_initializers")
    )
    symbolic = _initializers(document, globals_by_name, ("symbolic_initializers",))
    if initializers and symbolic and initializers.keys() & symbolic.keys():
        raise TypeError("invalid LLVM global initializer inventory")
    return LlvmBitcodeModule(
        target,
        layout,
        functions,
        (version[0], version[1], version[2]) if version is not None else None,
        globals_by_name,
        _object_layouts(document.get("global_layouts"), globals_by_name),
        initializers,
        symbolic_initializers=symbolic,
        declarations=declarations,
        referenced_declarations=referenced,
        global_imports=_global_imports(document, globals_by_name),
    )


def _functions(records: Any, layouts: Any) -> dict[str, LlvmFunctionAbi]:
    if (
        not isinstance(records, dict)
        or not isinstance(layouts, dict)
        or layouts.keys() - records.keys()
    ):
        raise TypeError("invalid LLVM function inventory")
    functions = {}
    for name, row in records.items():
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
        slots = (row[0], *row[1])
        layout_rows = layouts.get(name, ((),) * len(slots))
        if not isinstance(layout_rows, (list, tuple)) or len(layout_rows) != len(slots):
            raise TypeError("invalid LLVM callable layouts")
        result, *parameters = map(_value_abi, slots, layout_rows)
        functions[name] = LlvmFunctionAbi(result, tuple(parameters), *row[2:])
    return functions


def _declarations(
    document: dict[str, Any], definitions: dict[str, LlvmFunctionAbi]
) -> tuple[dict[str, LlvmFunctionAbi] | None, frozenset[str]]:
    if (
        not {"declarations", "declaration_layouts", "referenced_declarations"}
        & document.keys()
    ):
        return None, frozenset()
    declarations = _functions(
        document.get("declarations"), document.get("declaration_layouts", {})
    )
    if declarations.keys() & definitions.keys():
        raise TypeError("LLVM function is both declared and defined")
    return declarations, _referenced_names(
        document.get("referenced_declarations"), declarations
    )


def _referenced_names(data: Any, names: Collection[str]) -> frozenset[str]:
    if (
        not isinstance(data, (list, tuple))
        or any(not isinstance(name, str) or name not in names for name in data)
        or len(set(data)) != len(data)
    ):
        raise TypeError("invalid LLVM declaration references")
    return frozenset(data)


def _global_imports(
    document: dict[str, Any], definitions: dict[str, LlvmGlobalAbi] | None
) -> LlvmGlobalImports | None:
    if "global_imports" not in document:
        return None
    data = document["global_imports"]
    if not isinstance(data, dict):
        raise TypeError("invalid LLVM global import inventory")
    objects = _global_objects(data.get("objects"))
    if objects is None or objects.keys() & (definitions or {}).keys():
        raise TypeError("invalid LLVM global import declarations")
    return LlvmGlobalImports(
        objects,
        _object_layouts(data.get("layouts"), objects),
        _referenced_names(data.get("referenced"), objects),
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


def _initializers(
    document: dict[str, Any],
    globals_by_name: dict[str, LlvmGlobalAbi] | None,
    keys: tuple[str, ...],
) -> dict[str, str] | None:
    result: dict[str, str] = {}
    for key in keys:
        data = document.get(key)
        if data is None:
            continue
        if (
            not isinstance(data, dict)
            or globals_by_name is None
            or any(
                name not in globals_by_name
                or name in result
                or not isinstance(value, str)
                or not value
                or (
                    key == "integer_initializers"
                    and (
                        not globals_by_name[name].constant
                        or not value.startswith(globals_by_name[name].spelling + " ")
                    )
                )
                for name, value in data.items()
            )
        ):
            raise TypeError("invalid LLVM global initializer inventory")
        result.update(data)
    return result or None


def _object_layouts(
    data: Any,
    globals_by_name: dict[str, LlvmGlobalAbi] | None,
) -> dict[str, LlvmObjectLayout] | None:
    if data is None:
        return None
    if not isinstance(data, dict) or globals_by_name is None:
        raise TypeError("invalid LLVM global object layout inventory")
    layouts = {}
    for name, row in data.items():
        if name not in globals_by_name:
            raise TypeError("invalid LLVM global object layout record")
        layouts[name] = _object_layout(row)
    return layouts


def _object_layout(row: Any) -> LlvmObjectLayout:
    if (
        not isinstance(row, (list, tuple))
        or len(row) != 3
        or type(row[0]) is not int
        or row[0] < 0
        or type(row[1]) is not int
        or row[1] < 1
        or not isinstance(row[2], str)
        or not row[2]
    ):
        raise TypeError("invalid LLVM object layout record")
    return LlvmObjectLayout(*row)


def _encode_functions(
    document: dict[str, Any],
    records: dict[str, LlvmFunctionAbi],
    function_field: str,
    layout_field: str,
) -> None:
    functions = {}
    layouts = {}
    for name, function in records.items():
        slots = (function.result, *function.parameters)
        result, *parameters = ((slot.spelling, slot.attributes) for slot in slots)
        functions[name] = (result, parameters, *function[2:])
        if any(slot.layouts for slot in slots):
            layouts[name] = tuple(slot.layouts for slot in slots)
    document[function_field] = functions
    if layouts:
        document[layout_field] = layouts


def encode_llvm_bitcode(module: LlvmBitcodeModule) -> dict[str, Any]:
    # Keep the original function record shape for pre-layout readers.
    document: dict[str, Any] = {
        "target": module.target,
        "data_layout": module.data_layout,
        "reader_version": module.reader_version,
        "globals": module.globals,
        "global_layouts": module.global_layouts,
    }
    _encode_functions(document, module.definitions, "definitions", "callable_layouts")
    if module.declarations is not None:
        _encode_functions(
            document, module.declarations, "declarations", "declaration_layouts"
        )
        document["referenced_declarations"] = sorted(module.referenced_declarations)
    if module.literal_initializers and module.globals:
        # Keep the older field for immutable scalar integers. Older readers
        # can still compare those values without interpreting the newer field.
        integers: dict[str, str] = {}
        other_literals: dict[str, str] = {}
        for name, value in module.literal_initializers.items():
            obj = module.globals[name]
            spelling = obj.spelling
            output = (
                integers
                if obj.constant
                and spelling.startswith("i")
                and spelling[1:].isdigit()
                and value.startswith(spelling + " ")
                and value.split(" ", 1)[1] not in ("undef", "poison")
                else other_literals
            )
            output[name] = value
        if integers:
            document["integer_initializers"] = integers
        if other_literals:
            document["literal_initializers"] = other_literals
    if module.symbolic_initializers:
        document["symbolic_initializers"] = module.symbolic_initializers
    if imports := module.global_imports:
        document["global_imports"] = {
            "objects": imports.objects,
            "layouts": imports.layouts,
            "referenced": sorted(imports.referenced),
        }
    return document


LLVM_BITCODE: ExtensionFact[LlvmBitcodeModule] = ExtensionFact(
    name="abicheck.llvm_bitcode",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="LLVM function definitions were not observed",
    owner="ADR-062",
    encode=encode_llvm_bitcode,
    decode=decode_llvm_bitcode,
)
