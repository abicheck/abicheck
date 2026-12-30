# SPDX-License-Identifier: Apache-2.0
"""Recover direct C va_arg reads and same-TU forwarding to a static reader."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..source_abi import VARIADIC_HELPER_PREFIX
from .clang_nodes import _function_body
from .clang_variadic_selectors import (
    SINGLE_FORMAT_TYPES,
    format_literal,
    selector_branches,
)

_STATEMENTS = {"DeclStmt", "CallExpr", "ReturnStmt"}
Node = dict[str, Any]


def _direct_ref(node: Node) -> Node:
    while node.get("kind") in {"ImplicitCastExpr", "ParenExpr"}:
        children = node.get("inner", [])
        if len(children) != 1:
            return {}
        node = children[0]
    decl = node.get("referencedDecl")
    return decl if node.get("kind") == "DeclRefExpr" and isinstance(decl, dict) else {}


def _read_expression(
    node: Node, helpers: dict[str, str], pointers: dict[str, str]
) -> tuple[str, str]:
    args = node.get("inner", [])
    if node.get("kind") == "VAArgExpr" and len(args) == 1:
        ty = node.get("type")
        if isinstance(ty, dict):
            spelling = ty.get("desugaredQualType") or ty.get("qualType")
            if isinstance(spelling, str):
                return _direct_ref(args[0]).get("id", ""), spelling
    if node.get("kind") == "CallExpr" and len(args) == 2:
        callee = _direct_ref(args[0])
        if callee.get("kind") == "FunctionDecl":
            spelling = helpers.get(callee.get("name", ""), "")
        else:
            spelling = pointers.get(callee.get("id", ""), "")
        return _direct_ref(args[1]).get("id", ""), spelling
    if (
        node.get("kind") == "CallExpr"
        and len(args) == 5
        and _direct_ref(args[0]).get("name") == "__builtin_vsnprintf"
    ):
        return _direct_ref(args[4]).get("id", ""), SINGLE_FORMAT_TYPES.get(
            format_literal(args[3]), ""
        )
    return "", ""


def _lifetime(
    calls: list[tuple[int, Node]],
    read_index: int,
    list_id: str,
    local: set[str],
    parameter: str,
) -> Counter[str]:
    """Expected list references for one balanced start or copy/read sequence."""
    starts: dict[str, int] = {parameter: -1} if parameter else {}
    ends: dict[str, int] = {}
    copied_to = ""
    refs: Counter[str] = Counter({list_id: 1})
    for index, call in calls:
        args = call.get("inner", [])
        if len(args) < 2:
            return Counter()
        name = _direct_ref(args[0]).get("name")
        target = _direct_ref(args[1]).get("id")
        if not target or target not in local:
            return Counter()
        if name == "__builtin_va_start" and not parameter and not starts:
            starts[target] = index
        elif name == "__builtin_va_copy" and len(args) == 3 and not copied_to:
            source = _direct_ref(args[2]).get("id")
            if not source or source not in starts or source in ends or target in starts:
                return Counter()
            starts[target] = index
            copied_to = target
            refs[source] += 1
        elif name == "__builtin_va_end" and target in starts and target not in ends:
            ends[target] = index
        else:
            return Counter()
        refs[target] += 1
    if copied_to and list_id != copied_to:
        return Counter()
    return (
        refs
        if _balanced_read(starts, ends, list_id, parameter, read_index)
        else Counter()
    )


def _balanced_read(
    starts: dict[str, int],
    ends: dict[str, int],
    list_id: str,
    parameter: str,
    read_index: int,
) -> bool:
    return (
        starts.keys() - {parameter} == ends.keys()
        and list_id in starts
        and starts[list_id] < read_index
        and (list_id not in ends or read_index < ends[list_id])
    )


def _references_match(
    stmts: list[Node], read: Node, permitted_calls: set[int], expected: Counter[str]
) -> bool:
    pending = list(stmts)
    list_refs: Counter[str] = Counter()
    while pending:
        node = pending.pop()
        kind = node.get("kind")
        if kind == "VAArgExpr" and node is not read:
            return False
        if kind == "CallExpr" and id(node) not in permitted_calls:
            return False
        ref = _direct_ref(node).get("id") if kind == "DeclRefExpr" else None
        if ref and ref in expected:
            list_refs[ref] += 1
        pending.extend(node.get("inner", []))
    return list_refs == expected


def _record_reader_pointer(
    decl: Node, init: Node, helpers: dict[str, str], pointers: dict[str, str]
) -> None:
    target = _direct_ref(init)
    spelling = helpers.get(target.get("name", ""), "")
    if (
        target.get("kind") == "FunctionDecl"
        and spelling
        and "(*const)" in decl.get("type", {}).get("qualType", "")
    ):
        pointers[decl.get("id", "")] = spelling


def _single_read(
    stmts: list[Node], helpers: dict[str, str], *, parameter: str = ""
) -> str:
    """Read once from a local start/end pair or from the helper's parameter."""
    reads: list[tuple[int, Node, str, str]] = []
    calls: list[tuple[int, Node]] = []
    locals_before_read: set[str] = set()
    pointers: dict[str, str] = {}
    for index, stmt in enumerate(stmts):
        kind = stmt.get("kind")
        if kind not in _STATEMENTS or (kind == "ReturnStmt" and index + 1 < len(stmts)):
            return ""
        if kind == "DeclStmt":
            for decl in stmt.get("inner", []):
                if not reads and decl.get("kind") == "VarDecl":
                    locals_before_read.add(decl.get("id"))
                for init in decl.get("inner", []):
                    _record_reader_pointer(decl, init, helpers, pointers)
                    list_id, ty = _read_expression(init, helpers, pointers)
                    if list_id and ty:
                        reads.append((index, init, list_id, ty))
        elif kind == "CallExpr":
            calls.append((index, stmt))
        elif parameter:
            # A static reader may also return va_arg directly.
            for expr in stmt.get("inner", []):
                list_id, ty = _read_expression(expr, helpers, pointers)
                if list_id and ty:
                    reads.append((index, expr, list_id, ty))

    if len(reads) != 1:
        return ""
    ((read_index, read, list_id, ty),) = reads
    expected = _lifetime(calls, read_index, list_id, locals_before_read, parameter)
    if not expected:
        return ""
    permitted_calls = {id(read), *(id(call) for _, call in calls)}

    return ty if _references_match(stmts, read, permitted_calls, expected) else ""


def _parameters(node: Node) -> list[str]:
    return [
        child.get("id", "")
        for child in node.get("inner", [])
        if child.get("kind") == "ParmVarDecl"
    ]


def collect_variadic_protocols(
    root: Node,
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    reads: dict[str, str] = {}
    cases: dict[str, dict[str, str]] = {}
    helpers: dict[str, str] = {}
    for node in root.get("inner", []):
        if (
            node.get("kind") == "FunctionDecl"
            and node.get("storageClass") != "static"
            and (name := node.get("name"))
            and (symbol := node.get("mangledName"))
            and _hidden_reader(node)
        ):
            helpers[name] = VARIADIC_HELPER_PREFIX + symbol
    definitions = [
        (node, body["inner"])
        for node in root.get("inner", [])
        if node.get("kind") == "FunctionDecl"
        and (body := _function_body(node)) is not None
        and body.get("kind") == "CompoundStmt"
        and "inner" in body
    ]
    for node, stmts in definitions:
        params = _parameters(node)
        if (
            (node.get("storageClass") == "static" or _hidden_reader(node))
            and not node.get("variadic")
            and len(params) == 1
            and params[0]
            and (name := node.get("name"))
        ):
            ty = _single_read(stmts, {}, parameter=params[0])
            if node.get("storageClass") == "static":
                helpers[name] = ty
            elif symbol := node.get("mangledName"):
                reads[VARIADIC_HELPER_PREFIX + symbol] = ty

    for node, stmts in definitions:
        symbol = node.get("mangledName")
        if (
            node.get("variadic") is not True
            or node.get("storageClass") == "static"
            or not symbol
        ):
            continue
        read = _single_read(stmts, helpers)
        branches = {
            label: _single_read(branch, helpers)
            for label, branch in selector_branches(stmts, _parameters(node)).items()
        }
        if reads.setdefault(symbol, read) != read:
            reads[symbol] = ""
        if cases.setdefault(symbol, branches) != branches:
            cases[symbol] = {}
    return reads, {symbol: branches for symbol, branches in cases.items() if branches}


def _hidden_reader(node: Node) -> bool:
    attributes = node.get("inner", [])
    return any(
        attr.get("kind") == "VisibilityAttr" and attr.get("visibility") == "hidden"
        for attr in attributes
    ) and not any(
        attr.get("kind") in {"WeakAttr", "WeakRefAttr", "AliasAttr", "IFuncAttr"}
        for attr in attributes
    )
