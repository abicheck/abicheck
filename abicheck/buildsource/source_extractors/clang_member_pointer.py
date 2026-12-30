# SPDX-License-Identifier: Apache-2.0
"""Observe selected C++ pointer-to-member results in a bounded source fragment.

Model an argument-free function that reads one nonescaping file-local selector
and returns definite member addresses or null. Track member identity, not the
machine encoding of the pointer-to-member or the behavior of its target.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator

from .clang_variadic_selectors import Node, _equality, _literal, _operand


def _nodes(
    root: Node, scope: tuple[str, ...] = ()
) -> Iterator[tuple[Node, tuple[str, ...]]]:
    yield root, scope
    if root.get("kind") in {"NamespaceDecl", "CXXRecordDecl"}:
        name = root.get("name", "")
        if name:
            scope = (*scope, name)
    for child in root.get("inner", []):
        yield from _nodes(child, scope)


def _single_child(node: Node) -> Node:
    children = node.get("inner", [])
    return children[0] if len(children) == 1 else {}


def _ref(node: Node) -> str:
    leaf = _operand(node)
    if leaf.get("kind") != "DeclRefExpr":
        return ""
    return str(leaf.get("referencedDecl", {}).get("id", ""))


def _return_target(stmt: Node, members: dict[str, str]) -> str:
    if stmt.get("kind") != "ReturnStmt":
        return ""
    node = _single_child(stmt)
    path = ""
    if node.get("kind") == "CXXStaticCastExpr" and node.get("castKind") == "NoOp":
        node = _single_child(node)
    if node.get("kind") == "ImplicitCastExpr":
        cast = node.get("castKind")
        if cast == "NullToMemberPointer":
            if _single_child(node).get("kind") == "CXXNullPtrLiteralExpr":
                return "null member pointer"
            return ""
        if cast != "BaseToDerivedMemberPointer":
            return ""
        bases = [base.get("name", "") for base in node.get("path", [])]
        if not bases or not all(bases):
            return ""
        path = " via " + " -> ".join(bases)
        node = _single_child(node)
    if (
        node.get("kind") != "UnaryOperator"
        or node.get("opcode") != "&"
        or "::*" not in node.get("type", {}).get("qualType", "")
    ):
        return ""
    member = members.get(_ref(_single_child(node)))
    return member + path if member else ""


def _local_selector(
    declaration: Node, selectors: dict[str, str]
) -> tuple[str, str] | None:
    local = _single_child(declaration)
    if (
        local.get("kind") != "VarDecl"
        or not local.get("id")
        or local.get("storageClass")
    ):
        return None
    if local.get("type", {}).get("qualType") not in {
        "unsigned int",
        "const unsigned int",
        "volatile unsigned int",
    }:
        return None
    init = _single_child(local)
    if (
        init.get("castKind") != "LValueToRValue"
        or init.get("kind") != "ImplicitCastExpr"
    ):
        return None
    value = selectors.get(_ref(_single_child(init)))
    return (local["id"], value) if value is not None else None


def _function_target(
    function: Node, selectors: dict[str, str], members: dict[str, str]
) -> str:
    children = function.get("inner", [])
    if not children or any(child.get("kind") == "ParmVarDecl" for child in children):
        return ""
    body = children[-1]
    if body.get("kind") != "CompoundStmt":
        return ""
    statements = body.get("inner", [])
    if len(statements) < 3 or statements[0].get("kind") != "DeclStmt":
        return ""
    selector = _local_selector(statements[0], selectors)
    if selector is None:
        return ""
    local_id, value = selector
    selected = ""
    for stmt in statements[1:-1]:
        inside = stmt.get("inner", [])
        if stmt.get("kind") != "IfStmt" or len(inside) != 2:
            return ""
        condition, branch = inside
        equality = _equality(condition, [local_id])
        target = _return_target(branch, members)
        if equality is None or not target:
            return ""
        if not selected and equality[1] == value:
            selected = target
    fallback = _return_target(statements[-1], members)
    return (selected or fallback) if fallback else ""


def _selector_declarations(root: Node) -> Iterator[tuple[Node, str]]:
    for node in root.get("inner", []):
        if (
            node.get("kind") != "VarDecl"
            or node.get("storageClass") != "static"
            or not node.get("id")
        ):
            continue
        if node.get("tls") or node.get("type", {}).get("qualType") not in {
            "unsigned int",
            "const unsigned int",
            "volatile unsigned int",
        }:
            continue
        value = _literal(_single_child(node))
        if value is not None and 0 <= int(value) <= 32767:
            yield node, value


def _collect_selector_values(
    candidates: Iterable[tuple[Node, str]], references: Counter[str]
) -> dict[str, str]:
    return {
        node["id"]: value for node, value in candidates if references[node["id"]] == 1
    }


def _member_name(node: Node, scope: tuple[str, ...]) -> str:
    if not scope or not node.get("name") or node.get("isImplicit"):
        return ""
    name = "::".join((*scope, node["name"]))
    if node["kind"] == "CXXMethodDecl" and node.get("mangledName"):
        category = "virtual" if node.get("virtual") else "member"
        return f"{category} function {name} ({node['mangledName']})"
    if node["kind"] == "FieldDecl":
        return f"data member {name}"
    return ""


def collect_member_pointer_targets(root: Node) -> dict[str, dict[str, str]]:
    """Return definite member targets by linker symbol for single-TU analysis."""
    candidates = list(_selector_declarations(root))
    if not candidates:
        return {}
    members: dict[str, str] = {}
    references: Counter[str] = Counter()
    functions = []
    for node, scope in _nodes(root):
        kind = node.get("kind")
        if kind in {"GCCAsmStmt", "MSAsmStmt", "FileScopeAsmDecl", "AliasAttr"}:
            return {}
        if kind == "DeclRefExpr":
            references[_ref(node)] += 1
        elif kind in {"FieldDecl", "CXXMethodDecl"}:
            name = _member_name(node, scope) or members.get(
                node.get("previousDecl", "")
            )
            if name and node.get("id"):
                members[node["id"]] = name
        elif (
            kind == "FunctionDecl"
            and node.get("mangledName")
            and not node.get("inline")
        ):
            children = node.get("inner", [])
            if (
                children
                and children[-1].get("kind") == "CompoundStmt"
                and not any(
                    child.get("kind")
                    in {"AsmLabelAttr", "WeakAttr", "WeakRefAttr", "IFuncAttr"}
                    for child in children[:-1]
                )
            ):
                functions.append(node)
    selectors = _collect_selector_values(candidates, references)
    targets = {}
    for function in functions:
        if target := _function_target(function, selectors, members):
            targets[function["mangledName"]] = {"": target}
    return targets
