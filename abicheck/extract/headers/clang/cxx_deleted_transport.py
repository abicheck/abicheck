# SPDX-License-Identifier: Apache-2.0
"""Observe small C++ integer records passed by value on Linux.

Earlier Clang ABI modes pass some non-copyable classes as integers. A record
with unchanged layout and Itanium name can instead require an invisible
reference in a newer mode. Ask the header compiler for the actual lowering.
"""

from __future__ import annotations

import platform
import re
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from ....model.call_interface import (
    CLANG_DELETED_ARGUMENT_PREFIX,
    CLANG_RECORD_CALL_PREFIX,
)
from ....model.call_transport import RecordCall
from ...cache_dep_manifest import DepManifest
from .address_probe import address_ir
from .ast_inner import ast_inner

_TABLE = "_abicheck_deleted_argument"
_NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_DECL = re.compile(
    r"^declare (?:noundef )?(?:void|i32) @([a-zA-Z_]\w*)\((ptr|i32|i64)(?: noundef)?\)(?: #\d+)?$",
    re.M,
)
_ABI = {"ptr": "invisible reference", "i32": "direct i32", "i64": "direct i64"}


def _declarations(
    scope: dict[str, Any], prefix: str = ""
) -> Iterator[tuple[str, dict[str, Any]]]:
    """Stay outside function bodies, class scopes and uninstantiated templates."""
    for node in ast_inner(scope):
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        if kind == "LinkageSpecDecl":
            yield from _declarations(node, prefix)
            continue
        name = node.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            continue
        if kind == "NamespaceDecl":
            yield from _declarations(node, prefix + name + "::")
        elif kind in ("CXXRecordDecl", "FunctionDecl", "FunctionTemplateDecl"):
            yield prefix + name, node


_INTEGERS = {
    "int",
    "unsigned int",
    "long",
    "unsigned long",
    "long long",
    "unsigned long long",
}


def _integer_record(node: dict[str, Any]) -> bool:
    """A pointer wrapper can lower to ptr directly. Exclude that ambiguity."""
    if node.get("bases") or (node.get("definitionData") or {}).get("isPolymorphic"):
        return False
    fields = [
        f
        for f in ast_inner(node)
        if isinstance(f, dict) and f.get("kind") == "FieldDecl"
    ]
    return 1 <= len(fields) <= 2 and all(
        (f.get("type") or {}).get("qualType") in _INTEGERS for f in fields
    )


def _candidates(root: dict[str, Any], *, arm: bool = False) -> dict[str, str]:
    """Only unambiguous free functions with a by-value integer record."""
    nodes = list(_declarations(root))
    records = {
        name
        for name, n in nodes
        if n.get("kind") == "CXXRecordDecl"
        and n.get("completeDefinition")
        and (
            (arm and (n.get("definitionData") or {}).get("dtor", {}).get("nonTrivial"))
            or any(
                isinstance(c, dict)
                and c.get("kind") == "CXXConstructorDecl"
                and c.get("explicitlyDeleted")
                for c in ast_inner(n)
            )
        )
        and _integer_record(n)
    }
    if not records:
        return {}
    counts = Counter(
        name
        for name, n in nodes
        if n.get("kind") in ("FunctionDecl", "FunctionTemplateDecl")
    )
    result = {}
    for name, node in nodes:
        symbol = node.get("mangledName")
        if (
            node.get("kind") != "FunctionDecl"
            or node.get("storageClass") == "static"
            or node.get("variadic")
            or node.get("explicitlyDeleted")
            or counts[name] != 1
            or not isinstance(symbol, str)
            or not _NAME.fullmatch(symbol)
        ):
            continue
        params = [
            c
            for c in ast_inner(node)
            if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
        ]
        types = [c.get("type") or {} for c in params]
        names = [t.get("desugaredQualType") or t.get("qualType") for t in types]
        # A second, unrelated wrapper could lower to ptr without being
        # indirect. Keep only known records and unambiguous scalar neighbours.
        if not all(
            isinstance(t, str) and (t in records or t in _INTEGERS or t.endswith("*"))
            for t in names
        ):
            continue
        by_value = any(t in records for t in names)
        # AAPCS64 also changes the result register for trivial_abi. Only
        # anchor a named record result, never a pointer or a reference.
        ret = (node.get("type") or {}).get("qualType", "").partition(" (")[0]
        qualified = name.rpartition("::")[0]
        if by_value or (arm and (ret in records or f"{qualified}::{ret}" in records)):
            result[name] = symbol
    return result


def _lowered(ir: str, symbols: set[str]) -> dict[str, str]:
    if not re.search(
        r'^target triple = "x86_64-[^"\n]*\blinux\b[^"\n]*"$', ir, re.M
    ) or re.search(r'^target datalayout = "[^"\n]*\bp:32:', ir, re.M):
        return {}
    return {
        symbol: _ABI[operand]
        for symbol, operand in _DECL.findall(ir)
        if symbol in symbols
    }


_CALLS = "_abicheck_record_calls"
_FUNCTION = re.compile(
    r"^declare (?:noundef )?(void|i32|i64) @([a-zA-Z_]\w*)\((.*)\)(?: #\d+)?$", re.M
)
_OPERAND = re.compile(r"(i32|i64|ptr|\[2 x i64\])(?: noundef)?")
_HIDDEN = re.compile(
    r'ptr (?:dead_on_unwind )?(?:writable )?sret\(%(?:[\w.]+|"[^"]+")\) align [48]'
)


def _record_calls(ir: str, symbols: set[str]) -> dict[str, str]:
    """Record the whole call so that surrounding pointers retain their slots."""
    target = re.search(
        r'^target triple = "(x86_64|aarch64|arm64)-[^"\n]*\blinux\b[^"\n]*"$', ir, re.M
    )
    if not target or re.search(r'^target datalayout = "[^"\n]*\bp:32:', ir, re.M):
        return {}
    machine = "aarch64" if target[1] == "arm64" else target[1]
    calls = {}
    for ret, symbol, operands in _FUNCTION.findall(ir):
        if symbol not in symbols:
            continue
        args = operands.split(", ") if operands else []
        if args and ret == "void" and _HIDDEN.fullmatch(args[0]):
            args = args[1:]
            ret = "sret"
        parts = []
        for arg in args:
            match = _OPERAND.fullmatch(arg)
            if not match:
                break
            parts.append("i64x2" if match[1] == "[2 x i64]" else match[1])
        else:
            calls[machine + ":" + symbol] = RecordCall(tuple(parts), ret).encode()
    return calls


def record_deleted_arguments(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: DepManifest,
) -> None:
    if _TABLE in root or _CALLS in root or not headers:
        return
    arm = platform.machine() in ("aarch64", "arm64") or any(
        re.match(r"^(?:--?target=)?(?:aarch64|arm64)-", arg)
        for arg in command(headers[0])
    )
    candidates = _candidates(root, arm=arm)
    if not candidates:
        return
    ir = address_ir(headers, command, manifest, candidates, cpp=True)
    if ir is not None:
        symbols = set(candidates.values())
        root[_TABLE] = _lowered(ir, symbols)
        root[_CALLS] = _record_calls(ir, symbols)


def deleted_metadata(root: dict[str, Any]) -> dict[str, str]:
    recorded = root.get(_TABLE)
    if not isinstance(recorded, dict):
        return {}
    metadata = {
        CLANG_DELETED_ARGUMENT_PREFIX + symbol: kind
        for symbol, kind in recorded.items()
        if isinstance(symbol, str) and _NAME.fullmatch(symbol) and kind in _ABI.values()
    }
    calls = root.get(_CALLS)
    if isinstance(calls, dict):
        metadata.update(
            {
                CLANG_RECORD_CALL_PREFIX + key: value
                for key, value in calls.items()
                if isinstance(key, str) and isinstance(value, str)
            }
        )
    return metadata
