# SPDX-License-Identifier: Apache-2.0
"""Collect first-call C++ returns from a private thread-local counter."""

from __future__ import annotations

from collections import defaultdict

from ..source_abi_payload import TLS_FIRST_CALL
from .clang_member_pointer import _nodes, _ref, _single_child
from .clang_variadic_selectors import Node, _literal, _operand


def _local_body(node: Node) -> list[Node]:
    parts = node.get("inner", [])
    if parts and parts[-1].get("kind") == "CompoundStmt":
        return list(parts[-1].get("inner", []))
    return []


def _constant_read(
    helper: Node, globals_: dict[str, Node], uses: dict[str, set[str]]
) -> str | None:
    if (
        not helper.get("mangledName", "").startswith("_ZN12_GLOBAL__N_1")
        and helper.get("storageClass") != "static"
    ):
        return None
    body = _local_body(helper)
    if not body or body[-1].get("kind") != "ReturnStmt":
        return None
    value = _single_child(body[-1])
    if len(body) == 2 and body[0].get("kind") == "DeclStmt":
        local = _single_child(body[0])
        if (
            local.get("kind") != "VarDecl"
            or local.get("storageClass")
            or local.get("type", {}).get("qualType")
            not in {"int", "volatile int", "const int"}
            or _ref(value) != local.get("id")
        ):
            return None
        value = _single_child(local)
    elif len(body) != 1:
        return None
    source_id = _ref(value)
    source = globals_.get(source_id, {})
    if (
        len(uses.get(source_id, ())) != 1
        or source.get("tls")
        or source.get("type", {}).get("qualType")
        not in {"int", "volatile int", "const int"}
        or (
            source.get("storageClass") != "static"
            and not source.get("mangledName", "").startswith("_ZN12_GLOBAL__N_1")
        )
    ):
        return None
    number = _literal(_single_child(source))
    return number if number is not None and int(number) < 32767 else None


def _member_access(expr: Node) -> tuple[str, str, str] | None:
    if expr.get("kind") != "MemberExpr" or expr.get("isArrow"):
        return None
    operand = _single_child(expr)
    variable, member = _ref(operand), expr.get("referencedMemberDecl")
    if not variable or not member or operand.get("kind") != "DeclRefExpr":
        return None
    return variable, member, operand["id"]


def _first_postincrement(
    function: Node, uses: dict[str, set[str]]
) -> tuple[str, str] | None:
    body = _local_body(function)
    if not body or body[-1].get("kind") != "ReturnStmt":
        return None
    value = _single_child(body[-1])
    if (
        value.get("kind") != "UnaryOperator"
        or value.get("opcode") != "++"
        or not value.get("isPostfix")
    ):
        return None
    target = _member_access(_single_child(value))
    if target is None:
        return None
    variable, field, ref_id = target
    references = {ref_id}
    params = {
        decl["id"]
        for decl in function.get("inner", [])
        if decl.get("kind") == "ParmVarDecl"
    }
    for statement in body[:-1]:
        if statement.get("kind") != "BinaryOperator" or statement.get("opcode") != "=":
            return None
        parts = statement.get("inner", [])
        if len(parts) != 2:
            return None
        stored = _member_access(parts[0])
        if (
            stored is None
            or stored[0] != variable
            or stored[1] == field
            or _ref(parts[1]) not in params
        ):
            return None
        references.add(stored[2])
    return (variable, field) if references == uses.get(variable) else None


def _default_initializer(record: Node, field: str) -> Node:
    """Check the implicit constructor and the remaining trivial field initializers."""
    if record.get("bases") or not record.get("definitionData", {}).get("isAggregate"):
        return {}
    members = [
        member
        for member in record.get("inner", [])
        if member.get("kind") == "FieldDecl"
    ]
    for member in members:
        if member.get("id") == field:
            continue
        init = _operand(_single_child(member))
        if init.get("kind") not in {
            "IntegerLiteral",
            "CXXNullPtrLiteralExpr",
            "CXXBoolLiteralExpr",
        }:
            return {}
    for constructor in record.get("inner", []):
        if constructor.get("kind") != "CXXConstructorDecl":
            continue
        if any(
            item.get("kind") == "ParmVarDecl" for item in constructor.get("inner", [])
        ):
            continue
        if not constructor.get("isImplicit") or _local_body(constructor):
            return {}
    chosen: Node = next((m for m in members if m.get("id") == field), {})
    if chosen.get("type", {}).get("qualType") != "int":
        return {}
    return _single_child(chosen)


def _tls_initializer_value(
    variable: str,
    field: str,
    globals_: dict[str, Node],
    owners: dict[str, Node],
    functions: dict[str, Node],
    refs: dict[str, set[str]],
) -> str | None:
    tls = globals_.get(variable, {})
    owner = owners.get(field, {})
    creation = _single_child(tls)
    if (
        not tls.get("tls")
        or not tls.get("mangledName", "").startswith("_ZN12_GLOBAL__N_1")
        or creation.get("kind") != "CXXConstructExpr"
        or creation.get("inner")
        or tls.get("type", {}).get("qualType") != owner.get("name")
    ):
        return None
    init = _default_initializer(owner, field)
    if init.get("kind") != "CallExpr":
        return None
    helper = functions.get(_ref(_single_child(init)), {})
    return _constant_read(helper, globals_, refs)


def collect_tls_first_returns(root: Node) -> dict[str, dict[str, str]]:
    """Return first-call scalar results for a private, nonescaping TLS object."""
    if not any(
        child.get("kind") == "VarDecl" and child.get("tls")
        for namespace in root.get("inner", [])
        if namespace.get("kind") == "NamespaceDecl"
        for child in namespace.get("inner", [])
    ):
        return {}
    refs: dict[str, set[str]] = defaultdict(set)
    globals_: dict[str, Node] = {}
    functions: dict[str, Node] = {}
    owners: dict[str, Node] = {}
    for node, _ in _nodes(root):
        kind = node.get("kind")
        if kind in {
            "GCCAsmStmt",
            "MSAsmStmt",
            "FileScopeAsmDecl",
            "AsmLabelAttr",
            "AliasAttr",
            "WeakAttr",
            "WeakRefAttr",
            "IFuncAttr",
        }:
            return {}
        if kind == "DeclRefExpr":
            refs[_ref(node)].add(node["id"])
        elif kind == "VarDecl" and node.get("mangledName"):
            globals_[node["id"]] = node
        elif kind == "FunctionDecl" and node.get("mangledName"):
            functions[node["id"]] = node
        elif kind == "CXXRecordDecl" and node.get("completeDefinition"):
            for child in node.get("inner", []):
                if child.get("kind") == "FieldDecl":
                    owners[child["id"]] = node
    observations = {}
    for function in functions.values():
        result = _first_postincrement(function, refs)
        if result is None:
            continue
        variable, field = result
        literal = _tls_initializer_value(
            variable, field, globals_, owners, functions, refs
        )
        if literal is not None:
            observations[function["mangledName"]] = {TLS_FIRST_CALL: literal}
    return observations
