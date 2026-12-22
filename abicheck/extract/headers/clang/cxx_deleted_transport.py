# SPDX-License-Identifier: Apache-2.0
"""Observe Clang's by-value lowering for classes with deleted constructors.

Earlier Clang ABI modes pass some non-copyable classes as integers. A record
with unchanged layout and Itanium name can instead require an invisible
reference in a newer mode. Ask the header compiler for the actual lowering.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from ....model.call_interface import CLANG_DELETED_ARGUMENT_PREFIX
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


def _integer_record(node: dict[str, Any]) -> bool:
    """A pointer wrapper can lower to ptr directly. Exclude that ambiguity."""
    if node.get("bases") or (node.get("definitionData") or {}).get("isPolymorphic"):
        return False
    fields = [
        f
        for f in ast_inner(node)
        if isinstance(f, dict) and f.get("kind") == "FieldDecl"
    ]
    return len(fields) == 1 and (fields[0].get("type") or {}).get("qualType") in (
        "int",
        "unsigned int",
        "long",
        "unsigned long",
        "long long",
        "unsigned long long",
    )


def _candidates(root: dict[str, Any]) -> dict[str, str]:
    """Only unambiguous unary functions with a by-value record."""
    nodes = list(_declarations(root))
    records = {
        name
        for name, n in nodes
        if n.get("kind") == "CXXRecordDecl"
        and n.get("completeDefinition")
        and any(
            isinstance(c, dict)
            and c.get("kind") == "CXXConstructorDecl"
            and c.get("explicitlyDeleted")
            for c in ast_inner(n)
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
        if len(params) == 1:
            typ = params[0].get("type") or {}
            if (typ.get("desugaredQualType") or typ.get("qualType")) in records:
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


def record_deleted_arguments(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    manifest: DepManifest,
) -> None:
    if _TABLE in root:
        return
    candidates = _candidates(root)
    if not candidates:
        return
    ir = address_ir(headers, command, manifest, candidates, cpp=True)
    if ir is not None:
        root[_TABLE] = _lowered(ir, set(candidates.values()))


def deleted_metadata(root: dict[str, Any]) -> dict[str, str]:
    recorded = root.get(_TABLE)
    if not isinstance(recorded, dict):
        return {}
    return {
        CLANG_DELETED_ARGUMENT_PREFIX + symbol: kind
        for symbol, kind in recorded.items()
        if isinstance(symbol, str) and _NAME.fullmatch(symbol) and kind in _ABI.values()
    }
