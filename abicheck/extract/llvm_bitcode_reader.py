# SPDX-License-Identifier: Apache-2.0
"""Read LLVM function ABI with a version-matched libLLVM in a child process."""

from __future__ import annotations

import ctypes as c
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable

from ..model.llvm_bitcode import (
    LlvmBitcodeModule,
    LlvmFunctionAbi,
    LlvmGlobalAbi,
    LlvmGlobalImports,
    LlvmObjectLayout,
    LlvmValueAbi,
)
from ..storage.llvm_bitcode_facts import encode_llvm_bitcode

_CALL_ATTRIBUTES = (
    "align",
    "allocalign",
    "allocptr",
    "byref",
    "byval",
    "inalloca",
    "inreg",
    "nest",
    "noundef",
    "preallocated",
    "returned",
    "signext",
    "sret",
    "swiftasync",
    "swifterror",
    "swiftself",
    "zeroext",
)
_PTR, _UINT, _STR, _SIZE = c.c_void_p, c.c_uint, c.c_char_p, c.c_size_t
_UNQUOTED_NAME = re.compile(rb"[-A-Za-z0-9$._]+")
# LLVMTypeKind values from llvm-c/Core.h. Scalable vectors and target
# extension types have no portable fixed layout available through this API.
_STRUCT, _ARRAY = 10, 11
_FIXED_LEAVES = frozenset({1, 2, 3, 4, 5, 6, 8, 12, 13, 18})
_LayoutLookup = Callable[[int], LlvmObjectLayout | None]
# Bound how much an aggregate DAG can expand when LLVM prints it as a tree.
_MAX_LITERAL_ELEMENTS = 65536
_LOCAL_LINKAGES = frozenset({8, 9, 15, 16})
_IR_STRING = r'"(?:\\[0-9A-Fa-f]{2}|[^"\\])*"'
_IR_REFERENCE = re.compile(rf"@(?P<name>{_IR_STRING}|[-A-Za-z0-9$._]+)|{_IR_STRING}")


def _load_library(path: str) -> c.CDLL:
    llvm = c.CDLL(path)
    ptr_out = c.POINTER(_PTR)
    signatures = {
        "LLVMContextCreate": (_PTR,),
        "LLVMContextDispose": (None, _PTR),
        "LLVMCreateMemoryBufferWithContentsOfFile": (c.c_int, _STR, ptr_out, ptr_out),
        "LLVMDisposeMemoryBuffer": (None, _PTR),
        "LLVMParseBitcodeInContext2": (c.c_int, _PTR, _PTR, ptr_out),
        "LLVMDisposeModule": (None, _PTR),
        "LLVMGetTarget": (_STR, _PTR),
        "LLVMGetDataLayoutStr": (_STR, _PTR),
        "LLVMGetModuleDataLayout": (_PTR, _PTR),
        "LLVMGetFirstFunction": (_PTR, _PTR),
        "LLVMGetNextFunction": (_PTR, _PTR),
        "LLVMGetFirstGlobal": (_PTR, _PTR),
        "LLVMGetNextGlobal": (_PTR, _PTR),
        "LLVMIsGlobalConstant": (c.c_int, _PTR),
        "LLVMGetInitializer": (_PTR, _PTR),
        "LLVMIsAConstantInt": (_PTR, _PTR),
        "LLVMIsAConstantFP": (_PTR, _PTR),
        "LLVMIsAConstantAggregateZero": (_PTR, _PTR),
        "LLVMIsAConstantPointerNull": (_PTR, _PTR),
        "LLVMIsAUndefValue": (_PTR, _PTR),
        "LLVMIsAPoisonValue": (_PTR, _PTR),
        "LLVMIsAConstantDataArray": (_PTR, _PTR),
        "LLVMIsAConstantDataVector": (_PTR, _PTR),
        "LLVMIsAConstantArray": (_PTR, _PTR),
        "LLVMIsAConstantStruct": (_PTR, _PTR),
        "LLVMIsAConstantVector": (_PTR, _PTR),
        "LLVMIsAConstantExpr": (_PTR, _PTR),
        "LLVMIsAGlobalValue": (_PTR, _PTR),
        "LLVMGetNumOperands": (c.c_int, _PTR),
        "LLVMGetOperand": (_PTR, _PTR, _UINT),
        "LLVMPrintValueToString": (_PTR, _PTR),
        "LLVMGetAlignment": (_UINT, _PTR),
        "LLVMGetThreadLocalMode": (_UINT, _PTR),
        "LLVMTypeOf": (_PTR, _PTR),
        "LLVMGetPointerAddressSpace": (_UINT, _PTR),
        "LLVMGetTypeKind": (_UINT, _PTR),
        "LLVMTypeIsSized": (c.c_int, _PTR),
        "LLVMGetNumContainedTypes": (_UINT, _PTR),
        "LLVMGetSubtypes": (None, _PTR, ptr_out),
        "LLVMIsPackedStruct": (c.c_int, _PTR),
        "LLVMGetArrayLength2": (c.c_uint64, _PTR),
        "LLVMGetVectorSize": (_UINT, _PTR),
        "LLVMABISizeOfType": (c.c_uint64, _PTR, _PTR),
        "LLVMABIAlignmentOfType": (_UINT, _PTR, _PTR),
        "LLVMOffsetOfElement": (c.c_uint64, _PTR, _PTR, _UINT),
        "LLVMIsDeclaration": (c.c_int, _PTR),
        "LLVMGetIntrinsicID": (_UINT, _PTR),
        "LLVMGetFirstUse": (_PTR, _PTR),
        "LLVMGetValueName2": (_PTR, _PTR, c.POINTER(_SIZE)),
        "LLVMGlobalGetValueType": (_PTR, _PTR),
        "LLVMGetReturnType": (_PTR, _PTR),
        "LLVMCountParamTypes": (_UINT, _PTR),
        "LLVMGetParamTypes": (None, _PTR, ptr_out),
        "LLVMIsFunctionVarArg": (c.c_int, _PTR),
        "LLVMPrintTypeToString": (_PTR, _PTR),
        "LLVMDisposeMessage": (None, _PTR),
        "LLVMGetFunctionCallConv": (_UINT, _PTR),
        "LLVMGetLinkage": (_UINT, _PTR),
        "LLVMGetVisibility": (_UINT, _PTR),
        "LLVMGetAttributeCountAtIndex": (_UINT, _PTR, _UINT),
        "LLVMGetAttributesAtIndex": (None, _PTR, _UINT, ptr_out),
        "LLVMGetEnumAttributeKindForName": (_UINT, _STR, _SIZE),
        "LLVMIsEnumAttribute": (c.c_int, _PTR),
        "LLVMIsTypeAttribute": (c.c_int, _PTR),
        "LLVMGetEnumAttributeKind": (_UINT, _PTR),
        "LLVMGetEnumAttributeValue": (c.c_uint64, _PTR),
        "LLVMGetTypeAttributeValue": (_PTR, _PTR),
    }
    for name, (result, *parameters) in signatures.items():
        fn = getattr(llvm, name)
        fn.restype = result
        fn.argtypes = parameters
    return llvm


def _type_spelling(llvm: c.CDLL, value: int) -> str:
    text = llvm.LLVMPrintTypeToString(value)
    try:
        return c.string_at(text).decode("utf-8", "backslashreplace")
    finally:
        llvm.LLVMDisposeMessage(text)


def _attribute_codes(llvm: c.CDLL) -> dict[int, str]:
    codes = {
        llvm.LLVMGetEnumAttributeKindForName(name.encode("ascii"), len(name)): name
        for name in _CALL_ATTRIBUTES
    }
    codes.pop(0, None)
    return codes


def _llvm_name(name: bytes) -> str:
    if _UNQUOTED_NAME.fullmatch(name):
        return name.decode("ascii")
    escaped = "".join(
        chr(byte) if 32 <= byte < 127 and byte not in (34, 92) else f"\\{byte:02X}"
        for byte in name
    )
    return f'"{escaped}"'


def _reader_version(llvm: c.CDLL) -> tuple[int, int, int] | None:
    version = getattr(llvm, "LLVMGetVersion", None)
    if version is None:
        return None
    version.argtypes = [c.POINTER(_UINT)] * 3
    version.restype = None
    major, minor, patch = _UINT(), _UINT(), _UINT()
    version(c.byref(major), c.byref(minor), c.byref(patch))
    return major.value, minor.value, patch.value


def _slot(
    llvm: c.CDLL,
    fn: int,
    slot: int,
    value: int,
    codes: dict[int, str],
    layout_for: _LayoutLookup | None,
) -> LlvmValueAbi:
    size = llvm.LLVMGetAttributeCountAtIndex(fn, slot)
    attributes = {}
    layouts = {}
    if layout_for is not None and llvm.LLVMGetTypeKind(value) in (_STRUCT, _ARRAY):
        if layout := layout_for(value):
            layouts["value"] = layout
    entries = (_PTR * size)()
    if size:
        llvm.LLVMGetAttributesAtIndex(fn, slot, entries)
    for attribute in entries:
        typed = llvm.LLVMIsTypeAttribute(attribute)
        if not typed and not llvm.LLVMIsEnumAttribute(attribute):
            continue
        name = codes.get(llvm.LLVMGetEnumAttributeKind(attribute))
        if name is None:
            continue
        if typed:
            attr_type = llvm.LLVMGetTypeAttributeValue(attribute)
            attributes[name] = _type_spelling(llvm, attr_type)
            if layout_for is not None and (layout := layout_for(attr_type)):
                layouts[name] = layout
        else:
            attributes[name] = llvm.LLVMGetEnumAttributeValue(attribute)
    return LlvmValueAbi(
        _type_spelling(llvm, value),
        tuple(sorted(attributes.items())),
        tuple(sorted(layouts.items())),
    )


def _function(
    llvm: c.CDLL,
    fn: int,
    codes: dict[int, str],
    layout_for: _LayoutLookup | None,
) -> LlvmFunctionAbi:
    signature = llvm.LLVMGlobalGetValueType(fn)
    params = (_PTR * llvm.LLVMCountParamTypes(signature))()
    if params:
        llvm.LLVMGetParamTypes(signature, params)
    return LlvmFunctionAbi(
        _slot(llvm, fn, 0, llvm.LLVMGetReturnType(signature), codes, layout_for),
        tuple(
            _slot(llvm, fn, i, value, codes, layout_for)
            for i, value in enumerate(params, 1)
        ),
        bool(llvm.LLVMIsFunctionVarArg(signature)),
        llvm.LLVMGetFunctionCallConv(fn),
        llvm.LLVMGetLinkage(fn),
        llvm.LLVMGetVisibility(fn),
    )


def _fixed_layout(
    llvm: c.CDLL,
    target: int,
    typ: int,
    cache: dict[int, LlvmObjectLayout | None],
) -> LlvmObjectLayout | None:
    if typ in cache:
        return cache[typ]
    cache[typ] = None
    kind = llvm.LLVMGetTypeKind(typ)
    if kind in _FIXED_LEAVES:
        shape = _type_spelling(llvm, typ)
    elif kind in (_STRUCT, _ARRAY) and llvm.LLVMTypeIsSized(typ):
        members = (_PTR * llvm.LLVMGetNumContainedTypes(typ))()
        if members:
            llvm.LLVMGetSubtypes(typ, members)
        shapes = []
        for member in members:
            child = _fixed_layout(llvm, target, member, cache)
            if child is None:
                return None
            shapes.append(child.members)
        if kind == _STRUCT:
            fields = ", ".join(
                f"{llvm.LLVMOffsetOfElement(target, typ, index)}: {member}"
                for index, member in enumerate(shapes)
            )
            shape = (
                f"packed {{{fields}}}"
                if llvm.LLVMIsPackedStruct(typ)
                else f"{{{fields}}}"
            )
        else:
            shape = f"[{llvm.LLVMGetArrayLength2(typ)} x {shapes[0]}]"
    else:
        return None
    layout = LlvmObjectLayout(
        llvm.LLVMABISizeOfType(target, typ),
        llvm.LLVMABIAlignmentOfType(target, typ),
        shape,
    )
    cache[typ] = layout
    return layout


def _initializer_text(
    llvm: c.CDLL, initializer: int, references: dict[str, int] | None = None
) -> str | None:
    """Limit printed expansion and collect only references in supported value trees."""
    remaining = _MAX_LITERAL_ELEMENTS
    pending = [initializer]
    while pending:
        value = pending.pop()
        remaining -= 1
        if llvm.LLVMIsAConstantDataArray(value):
            remaining -= llvm.LLVMGetArrayLength2(llvm.LLVMTypeOf(value))
        elif llvm.LLVMIsAConstantDataVector(value):
            remaining -= llvm.LLVMGetVectorSize(llvm.LLVMTypeOf(value))
        elif (
            llvm.LLVMIsAConstantArray(value)
            or llvm.LLVMIsAConstantStruct(value)
            or llvm.LLVMIsAConstantVector(value)
            or (references is not None and llvm.LLVMIsAConstantExpr(value))
        ):
            count = llvm.LLVMGetNumOperands(value)
            if count + len(pending) > remaining:
                return None
            pending.extend(llvm.LLVMGetOperand(value, index) for index in range(count))
        elif references is not None and llvm.LLVMIsAGlobalValue(value):
            size = _SIZE()
            address = llvm.LLVMGetValueName2(value, c.byref(size))
            if not size.value:
                return None
            name = _llvm_name(c.string_at(address, size.value))
            if name[0].isdigit():
                name = f'"{name}"'
            references[name] = value
        elif not (
            llvm.LLVMIsAConstantInt(value)
            or llvm.LLVMIsAConstantFP(value)
            or llvm.LLVMIsAConstantAggregateZero(value)
            or llvm.LLVMIsAConstantPointerNull(value)
            or llvm.LLVMIsAUndefValue(value)
            or llvm.LLVMIsAPoisonValue(value)
        ):
            return None
        if remaining < len(pending):
            return None
    # LLVMPrintValueToString prints a definition for a direct global reference.
    if references and llvm.LLVMIsAGlobalValue(initializer):
        return f"{_type_spelling(llvm, llvm.LLVMTypeOf(initializer))} @{next(iter(references))}"
    # Preserve the exact LLVM spelling, including wide integers and NaN payloads.
    text = llvm.LLVMPrintValueToString(initializer)
    try:
        return c.string_at(text).decode("utf-8", "backslashreplace")
    finally:
        llvm.LLVMDisposeMessage(text)


def _symbolic_initializer(
    llvm: c.CDLL, initializer: int, local_literals: dict[str, str]
) -> str | None:
    references: dict[str, int] = {}
    text = _initializer_text(llvm, initializer, references)
    if text is None or not references:
        return text
    local_names = {
        name
        for name, value in references.items()
        if llvm.LLVMGetLinkage(value) in _LOCAL_LINKAGES
    }
    if local_names - local_literals.keys():
        return None
    seen: set[str] = set()
    local_order: dict[str, int] = {}

    def replace_reference(match: re.Match[str]) -> str:
        name = match["name"]
        if name is None:
            return match[0]
        seen.add(name)
        if name not in local_names:
            return match[0]
        # Local identities are scoped to the initializer. Repeated references
        # preserve sharing while independently named objects use their initial data.
        ordinal = local_order.setdefault(name, len(local_order))
        return f"@<local:{ordinal}:{local_literals[name]}>"

    normalized = _IR_REFERENCE.sub(replace_reference, text)
    return normalized if seen == references.keys() else None


def _global_objects(
    llvm: c.CDLL,
    module: c.c_void_p,
    layout_for: _LayoutLookup | None,
) -> tuple[
    dict[str, LlvmGlobalAbi],
    dict[str, LlvmObjectLayout] | None,
    dict[str, str],
    dict[str, str],
    LlvmGlobalImports,
]:
    objects: dict[str, LlvmGlobalAbi] = {}
    declared: dict[str, LlvmGlobalAbi] = {}
    referenced: set[str] = set()
    initializers: dict[str, str] = {}
    deferred: dict[str, int] = {}
    local_literals: dict[str, str] = {}
    layouts: dict[str, LlvmObjectLayout] | None = {} if layout_for is not None else None
    declared_layouts: dict[str, LlvmObjectLayout] | None = (
        {} if layout_for is not None else None
    )
    length = _SIZE()
    current = llvm.LLVMGetFirstGlobal(module)
    while current:
        value = llvm.LLVMGetValueName2(current, c.byref(length))
        name = _llvm_name(c.string_at(value, length.value))
        if name in objects or name in declared:
            raise ValueError("LLVM module has a repeated global object name")
        typ = llvm.LLVMGlobalGetValueType(current)
        obj = LlvmGlobalAbi(
            _type_spelling(llvm, typ),
            bool(llvm.LLVMIsGlobalConstant(current)),
            llvm.LLVMGetAlignment(current),
            llvm.LLVMGetPointerAddressSpace(llvm.LLVMTypeOf(current)),
            llvm.LLVMGetThreadLocalMode(current),
            llvm.LLVMGetLinkage(current),
            llvm.LLVMGetVisibility(current),
        )
        if llvm.LLVMIsDeclaration(current):
            declared[name] = obj
            selected_layouts = declared_layouts
            if llvm.LLVMGetFirstUse(current):
                referenced.add(name)
        else:
            objects[name] = obj
            selected_layouts = layouts
            if initializer := llvm.LLVMGetInitializer(current):
                literal = _initializer_text(llvm, initializer)
                if literal is None:
                    deferred[name] = initializer
                else:
                    initializers[name] = literal
                    if obj.linkage in _LOCAL_LINKAGES:
                        # Include the address space and object traits along
                        # with the typed literal, without embedding large data.
                        material = repr((obj[:5], literal)).encode("utf-8")
                        local_literals[name] = hashlib.sha256(material).hexdigest()
        if (
            selected_layouts is not None
            and layout_for is not None
            and (layout := layout_for(typ))
        ):
            selected_layouts[name] = layout
        current = llvm.LLVMGetNextGlobal(current)
    symbolic = {
        name: rendered
        for name, initializer in deferred.items()
        if (rendered := _symbolic_initializer(llvm, initializer, local_literals))
        is not None
    }
    imports = LlvmGlobalImports(declared, declared_layouts, frozenset(referenced))
    return objects, layouts, initializers, symbolic, imports


def _read(llvm: c.CDLL, path: str) -> LlvmBitcodeModule:
    context = llvm.LLVMContextCreate()
    buffer, module, error = _PTR(), _PTR(), _PTR()
    try:
        if llvm.LLVMCreateMemoryBufferWithContentsOfFile(
            os.fsencode(path), c.byref(buffer), c.byref(error)
        ):
            raise ValueError(c.string_at(error).decode("utf-8", "replace"))
        if llvm.LLVMParseBitcodeInContext2(context, buffer, c.byref(module)):
            raise ValueError("LLVM could not decode the bitcode module")
        layout = llvm.LLVMGetDataLayoutStr(module).decode("ascii")
        target = llvm.LLVMGetModuleDataLayout(module) if layout else None
        cache: dict[int, LlvmObjectLayout | None] = {}

        def layout_for(typ: int) -> LlvmObjectLayout | None:
            return (
                _fixed_layout(llvm, target, typ, cache) if target is not None else None
            )

        lookup = layout_for if target is not None else None
        definitions: dict[str, LlvmFunctionAbi] = {}
        declarations: dict[str, LlvmFunctionAbi] = {}
        referenced_declarations: set[str] = set()
        codes, length = _attribute_codes(llvm), _SIZE()
        fn = llvm.LLVMGetFirstFunction(module)
        while fn:
            is_declaration = llvm.LLVMIsDeclaration(fn)
            if not is_declaration or not llvm.LLVMGetIntrinsicID(fn):
                value = llvm.LLVMGetValueName2(fn, c.byref(length))
                name = _llvm_name(c.string_at(value, length.value))
                if name in definitions or name in declarations:
                    raise ValueError("LLVM module has a repeated function name")
                function = _function(llvm, fn, codes, lookup)
                if is_declaration:
                    declarations[name] = function
                    if llvm.LLVMGetFirstUse(fn):
                        referenced_declarations.add(name)
                else:
                    definitions[name] = function
            fn = llvm.LLVMGetNextFunction(fn)
        objects, object_layouts, initializers, symbolic, imports = _global_objects(
            llvm, module, lookup
        )
        return LlvmBitcodeModule(
            llvm.LLVMGetTarget(module).decode("ascii"),
            layout,
            definitions,
            _reader_version(llvm),
            objects,
            object_layouts,
            initializers,
            symbolic_initializers=symbolic,
            declarations=declarations,
            referenced_declarations=frozenset(referenced_declarations),
            global_imports=imports,
        )
    finally:
        if module.value:
            llvm.LLVMDisposeModule(module)
        if buffer.value:
            llvm.LLVMDisposeMemoryBuffer(buffer)
        if error.value:
            llvm.LLVMDisposeMessage(error)
        llvm.LLVMContextDispose(context)


def main() -> int:
    try:
        library, path = sys.argv[1:]
        sys.stdout.write(
            json.dumps(encode_llvm_bitcode(_read(_load_library(library), path)))
        )
    except (AttributeError, OSError, ValueError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
