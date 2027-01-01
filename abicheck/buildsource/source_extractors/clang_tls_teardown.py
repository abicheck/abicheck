# SPDX-License-Identifier: Apache-2.0
"""Model bounded callback traces from private glibc TLS registrations."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from ..source_abi_payload import TLS_CALLBACK_SCHEDULE
from .clang_member_pointer import _nodes, _ref, _single_child
from .clang_tls_first_return import _local_body
from .clang_variadic_selectors import Node, _literal, _operand

_PRIVATE = "_ZN12_GLOBAL__N_1"
_OPAQUE = {
    "GCCAsmStmt",
    "MSAsmStmt",
    "FileScopeAsmDecl",
    "AliasAttr",
    "WeakAttr",
    "WeakRefAttr",
    "IFuncAttr",
    "AsmLabelAttr",
    "CleanupAttr",
}


def _type(node: Node) -> str:
    ty = node.get("type", {})
    return str(ty.get("desugaredQualType", ty.get("qualType", "")))


def _parameters(function: Node) -> tuple[str, str] | None:
    params = [
        node for node in function.get("inner", []) if node.get("kind") == "ParmVarDecl"
    ]
    if (
        len(params) != 2
        or re.sub(r"\s+", "", _type(params[0])) != "void(*)(void*,unsignedint)"
        or _type(params[1]) != "void *"
    ):
        return None
    return params[0]["id"], params[1]["id"]


def _member(node: Node) -> str:
    leaf = _operand(node)
    if (
        leaf.get("kind") == "MemberExpr"
        and _single_child(leaf).get("kind") == "CXXThisExpr"
    ):
        return str(leaf.get("referencedMemberDecl", ""))
    return ""


@dataclass(frozen=True)
class _Object:
    constructor: tuple[int | str, ...]
    destructor: tuple[int | str, ...]
    calls: Counter[str]
    record_type: str
    creation: str


def _actions(
    statements: list[Node],
    bindings: tuple[str, str],
    functions: set[str],
    flags: dict[str, bool],
    calls: Counter[str],
    *,
    from_member: bool = False,
) -> tuple[int | str, ...] | None:
    identify = _member if from_member else _ref
    actions: list[int | str] = []
    hook, context = bindings
    for node in statements:
        enabled = True
        if node.get("kind") == "IfStmt":
            parts = node.get("inner", [])
            if len(parts) != 2 or _ref(parts[0]) not in flags:
                return None
            enabled = flags[_ref(parts[0])]
            node = parts[1]
        args = node.get("inner", [])
        if node.get("kind") != "CallExpr" or len(args) != 3:
            return None
        if identify(args[0]) == hook and identify(args[1]) == context:
            number = _literal(args[2])
            if number is None or int(number) >= 2**32:
                return None
            if enabled:
                actions.append(int(number))
        elif (
            _ref(args[0]) in functions
            and (identify(args[1]), identify(args[2])) == bindings
        ):
            target = _ref(args[0])
            calls[target] += 1
            if enabled:
                actions.append(target)
        else:
            return None
    return tuple(actions)


def _record(
    record: Node,
    record_type: str,
    creation: Node,
    functions: set[str],
    flags: dict[str, bool],
) -> _Object | None:
    if record.get("bases"):
        return None
    members = [
        node for node in record.get("inner", []) if node.get("kind") == "FieldDecl"
    ]
    if len(members) != 2 or any(field.get("inner") for field in members):
        return None
    if (
        re.sub(r"\s+", "", _type(members[0])) != "void(*)(void*,unsignedint)"
        or _type(members[1]) != "void *"
    ):
        return None
    bindings = (members[0]["id"], members[1]["id"])
    methods = [node for node in record.get("inner", []) if not node.get("isImplicit")]
    destructors = [node for node in methods if node.get("kind") == "CXXDestructorDecl"]
    if (
        len(destructors) != 1
        or destructors[0].get("virtual")
        or not _local_body(destructors[0])
    ):
        return None
    calls: Counter[str] = Counter()
    destruction = _actions(
        _local_body(destructors[0]), bindings, functions, flags, calls, from_member=True
    )
    if destruction is None:
        return None
    if creation.get("kind") == "InitListExpr":
        if not record.get("definitionData", {}).get("isAggregate"):
            return None
        return _Object((), destruction, calls, record_type, creation["id"])
    constructors = [
        node for node in methods if node.get("kind") == "CXXConstructorDecl"
    ]
    if creation.get("kind") != "CXXConstructExpr" or len(constructors) != 1:
        return None
    constructor = constructors[0]
    params = _parameters(constructor)
    initializers = [
        node
        for node in constructor.get("inner", [])
        if node.get("kind") == "CXXCtorInitializer"
    ]
    if (
        params is None
        or tuple(node.get("anyInit", {}).get("id") for node in initializers) != bindings
        or tuple(_ref(_single_child(node)) for node in initializers) != params
    ):
        return None
    construction = _actions(
        _local_body(constructor), bindings, functions, flags, calls, from_member=True
    )
    return (
        None
        if construction is None
        else _Object(construction, destruction, calls, record_type, creation["id"])
    )


def _object(
    function: Node,
    records: dict[str, Node],
    functions: set[str],
    flags: dict[str, bool],
) -> _Object | None:
    params = _parameters(function)
    body = _local_body(function)
    if params is None or len(body) != 1 or body[0].get("kind") != "DeclStmt":
        return None
    variable = _single_child(body[0])
    if (
        variable.get("kind") != "VarDecl"
        or variable.get("tls") != "dynamic"
        or variable.get("storageClass") != "static"
    ):
        return None
    record = records.get(_type(variable))
    creation = _single_child(variable)
    if (
        record is None
        or records.get(_type(creation)) is not record
        or tuple(_ref(arg) for arg in creation.get("inner", [])) != params
    ):
        return None
    return _record(record, record["name"], creation, functions, flags)


def _without_forwarding(statements: list[Node], hook: str) -> list[Node]:
    """Accept the local, transparent spill of the original callback value."""
    if len(statements) < 2 or statements[0].get("kind") != "DeclStmt":
        return statements
    var = _single_child(statements[0])
    assignment = statements[1]
    if (
        var.get("kind") == "VarDecl"
        and not var.get("storageClass")
        and re.sub(r"\s+", "", _type(var))
        in {"void(*)(void*,unsignedint)", "void(*volatile)(void*,unsignedint)"}
        and _ref(_single_child(var)) == hook
        and assignment.get("kind") == "BinaryOperator"
        and assignment.get("opcode") == "="
        and tuple(_ref(arg) for arg in assignment["inner"]) == (hook, var["id"])
    ):
        return statements[2:]
    return statements


def _schedule(
    entry: tuple[int | str, ...], objects: dict[str, _Object]
) -> tuple[list[int], list[int]] | None:
    stack: list[str] = []
    initialized: set[str] = set()
    active: set[str] = set()

    def walk(actions: tuple[int | str, ...], events: list[int]) -> bool:
        for event in actions:
            if isinstance(event, int):
                events.append(event)
                if len(events) > 64:
                    return False
            elif event in active:
                return False
            elif event not in initialized:
                if event not in objects:
                    return False
                active.add(event)
                if not walk(objects[event].constructor, events):
                    return False
                active.remove(event)
                initialized.add(event)
                stack.append(event)
        return True

    first: list[int] = []
    exit_: list[int] = []
    if not walk(entry, first):
        return None
    while stack:
        if not walk(objects[stack.pop()].destructor, exit_):
            return None
    return first, exit_


def _private_record_definitions(nodes: list[Node]) -> dict[str, Node] | None:
    records: dict[str, Node] = {}
    for node in nodes:
        if node.get("kind") == "NamespaceDecl" and not node.get("name"):
            for record in node.get("inner", []):
                if record.get("kind") == "CXXRecordDecl" and record.get(
                    "completeDefinition"
                ):
                    name = "(anonymous namespace)::" + record["name"]
                    if name in records:
                        return None
                    records[name] = record
    # Clang 22 can omit desugaredQualType for an unqualified local use.
    # A second declaration, even an alias, makes a bare name insufficient.
    names = Counter(
        node.get("name")
        for node in nodes
        if not node.get("isImplicit")
        and node.get("kind")
        in {"CXXRecordDecl", "RecordDecl", "TypeAliasDecl", "TypedefDecl", "EnumDecl"}
    )
    for record in list(records.values()):
        if names[record["name"]] == 1:
            records[record["name"]] = record
    return records


def collect_tls_teardown(root: Node) -> dict[str, dict[str, str]]:
    """Accept complete private helper graphs with parameter-preserving calls."""
    if not any(
        stmt.get("kind") == "DeclStmt" and _single_child(stmt).get("tls")
        for namespace in root.get("inner", [])
        if namespace.get("kind") == "NamespaceDecl" and not namespace.get("name")
        for function in namespace.get("inner", [])
        if function.get("kind") == "FunctionDecl"
        for stmt in _local_body(function)
    ):
        return {}
    nodes = [node for node, _ in _nodes(root)]
    if any(node.get("kind") in _OPAQUE for node in nodes):
        return {}
    counts = Counter(_ref(node) for node in nodes if node.get("kind") == "DeclRefExpr")
    flags = {
        node["id"]: bool(_single_child(node)["value"])
        for node in nodes
        if node.get("kind") == "VarDecl"
        and node.get("mangledName", "").startswith(_PRIVATE)
        and _type(node) in {"bool", "volatile bool", "const bool"}
        and counts[node["id"]] == 1
        and _single_child(node).get("kind") == "CXXBoolLiteralExpr"
    }
    records = _private_record_definitions(nodes)
    if records is None:
        return {}
    functions = {
        node["id"]: node
        for node in nodes
        if node.get("kind") == "FunctionDecl"
        and node.get("mangledName", "").startswith(_PRIVATE)
        and _local_body(node)
    }
    if not 0 < len(functions) <= 12:
        return {}
    names = set(functions)
    objects = {
        name: item
        for name, function in functions.items()
        if (item := _object(function, records, names, flags)) is not None
    }
    owned_types = {item.record_type: item.creation for item in objects.values()}
    if len(owned_types) != len(objects) or any(
        node.get("kind")
        in {"CXXConstructExpr", "CXXTemporaryObjectExpr", "InitListExpr"}
        and (record := records.get(_type(node))) is not None
        and record["name"] in owned_types
        and node.get("id") != owned_types[record["name"]]
        for node in nodes
    ):
        return {}
    internal: Counter[str] = Counter()
    for item in objects.values():
        internal.update(item.calls)
    results = {}
    for node in nodes:
        if node.get("kind") != "FunctionDecl" or node.get("name") != node.get(
            "mangledName"
        ):
            continue
        params = _parameters(node)
        if params is None:
            continue
        statements = _without_forwarding(_local_body(node), params[0])
        calls = internal.copy()
        entry = _actions(statements, params, set(objects), flags, calls)
        if (
            not entry
            or any(calls[name] != counts[name] for name in objects)
            or (trace := _schedule(entry, objects)) is None
            or not trace[1]
        ):
            continue
        init, teardown = trace
        results[node["mangledName"]] = {
            TLS_CALLBACK_SCHEDULE: f"initialize={init}; thread exit={teardown}"
        }
    return results
