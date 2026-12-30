# SPDX-License-Identifier: Apache-2.0
"""Clang observations for guarded initialization and TLS registration."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from abicheck.buildsource.source_extractors.clang_member_pointer import _ref
from abicheck.buildsource.source_extractors.clang_variadic_selectors import _operand

Node = dict[str, Any]


def walk(node: Node) -> Iterator[Node]:
    pending = [node]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(children(item)))


def children(node: Node) -> list[Node]:
    return node.get("inner", [])


def _direct_call(node: Node, declarations: set[str]) -> bool:
    parts = children(node)
    return (
        node.get("kind") == "CallExpr"
        and bool(parts)
        and _ref(parts[0]) in declarations
    )


def _bool(node: Node) -> int | None:
    value = node.get("value")
    if node.get("kind") == "CXXBoolLiteralExpr" and isinstance(value, bool):
        return int(value)
    return None


def constant_vars(nodes: list[Node]) -> dict[str, int]:
    """Read direct private initialization constants for read-only controls."""
    read = {
        id(ref)
        for parent in nodes
        if parent.get("kind") == "ImplicitCastExpr"
        and parent.get("castKind") == "LValueToRValue"
        for ref in children(parent)
        if ref.get("kind") == "DeclRefExpr"
    }
    escaped = {
        _ref(node)
        for node in nodes
        if node.get("kind") == "DeclRefExpr" and id(node) not in read
    }
    result = {}
    for node in nodes:
        name = node.get("mangledName", "")
        ty = node.get("type", {}).get("qualType", "")
        values = children(node)
        if (
            node.get("kind") != "VarDecl"
            or "volatile " not in ty
            or not name.startswith(("_ZL", "_ZN12_GLOBAL__N_1"))
            or len(values) != 1
            or node["id"] in escaped
        ):
            continue
        initial = _operand(values[0])
        boolean = _bool(initial)
        if boolean is not None:
            result[node["id"]] = boolean
        elif initial.get("kind") == "IntegerLiteral" and str(
            initial.get("value", "")
        ) in {"0", "1", "2", "3", "4", "5"}:
            result[node["id"]] = int(initial["value"])
    return result


def _constant_test(node: Node, constants: dict[str, int], operator: str) -> int | None:
    node = _operand(node)
    if node.get("kind") == "BinaryOperator" and node.get("opcode") == operator:
        return constants.get(_ref(children(node)[0]))
    return None


def _seal_in_catch(node: Node, constants: dict[str, int]) -> int | None:
    if node.get("kind") != "CXXCatchStmt":
        return None
    body = children(node)[-1]
    statements = children(body)
    if (
        len(statements) != 2
        or statements[1].get("kind") != "CXXThrowExpr"
        or children(statements[1])
    ):
        return None
    branch = statements[0]
    if branch.get("kind") != "IfStmt" or len(children(branch)) != 2:
        return None
    condition, failure_return = children(branch)
    return (
        constants.get(_ref(condition))
        if failure_return.get("kind") == "ReturnStmt"
        else None
    )


def _parts(node: Node, *kinds: str) -> tuple[Node, ...]:
    parts = children(node)
    if len(parts) == len(kinds) and all(
        not kind or part.get("kind") == kind
        for part, kind in zip(parts, kinds, strict=True)
    ):
        return tuple(parts)
    return tuple({} for _ in kinds)


def _type(node: Node) -> str:
    types = node.get("type", {})
    return str(types.get("desugaredQualType", types.get("qualType", "")))


def _minus_one_return(node: Node) -> bool:
    if node.get("kind") != "ReturnStmt":
        return False
    (minus,) = _parts(node, "UnaryOperator")
    (one,) = _parts(minus, "IntegerLiteral")
    return minus.get("opcode") == "-" and one.get("value") == "1"


def _catch_all(node: Node) -> Node:
    param, body = _parts(node, "", "CompoundStmt")
    return (
        body
        if node.get("kind") == "CXXCatchStmt"
        and param.get("id", "0x0") == "0x0"
        and "kind" not in param
        else {}
    )


def retry_policies(
    nodes: list[Node], exports: dict[str, Node], imports: set[str]
) -> dict[str, bool]:
    """Prove return of the guarded value after a single failing callback.

    The accepted function contains one static int, immediately initialized
    by a lambda invoking the callback. Its catch-all admits only sealing
    with -1 or rethrowing, and the outer catch-all returns -1.
    """
    if (
        not {"__cxa_guard_acquire", "__cxa_guard_abort", "__cxa_guard_release"}
        <= imports
        or {"dlsym", "dlvsym"} & imports
    ):
        return {}
    constants = constant_vars(nodes)
    results = {}
    for name, function in exports.items():
        signature_and_body = [
            part
            for part in children(function)
            if not part.get("kind", "").endswith("Attr")
        ]
        arg, body = _parts({"inner": signature_and_body}, "ParmVarDecl", "CompoundStmt")
        if _type(arg) != "int (*)()" or not _type(function).startswith("int ("):
            continue
        (outer,) = _parts(body, "CXXTryStmt")
        outer_body, outer_catch = _parts(outer, "CompoundStmt", "CXXCatchStmt")
        (fallback,) = _parts(_catch_all(outer_catch), "ReturnStmt")
        statements = children(outer_body)
        if len(statements) not in (2, 3) or not _minus_one_return(fallback):
            continue
        (guarded,) = _parts(statements[0], "VarDecl")
        (cleanup,) = _parts(guarded, "ExprWithCleanups")
        (invoke,) = _parts(cleanup, "CXXOperatorCallExpr")
        callee, receiver = _parts(invoke, "ImplicitCastExpr", "ImplicitCastExpr")
        (temporary,) = _parts(receiver, "MaterializeTemporaryExpr")
        (closure,) = _parts(temporary, "LambdaExpr")
        record, capture, closure_body = _parts(
            closure, "CXXRecordDecl", "DeclRefExpr", "CompoundStmt"
        )
        if (
            statements[0].get("kind") != "DeclStmt"
            or guarded.get("storageClass") != "static"
            or _type(guarded) != "const int"
            or _ref(capture) != arg.get("id")
            or not any(
                method.get("kind") == "CXXMethodDecl"
                and method.get("id") == _ref(callee)
                for method in children(record)
            )
        ):
            continue
        returned_id = guarded["id"]
        if len(statements) == 3:
            (copy,) = _parts(statements[1], "VarDecl")
            (value,) = _parts(copy, "ImplicitCastExpr")
            if (
                statements[1].get("kind") != "DeclStmt"
                or _type(copy) != "volatile int"
                or _ref(value) != returned_id
            ):
                continue
            returned_id = copy["id"]
        (returned,) = _parts(statements[-1], "ImplicitCastExpr")
        if statements[-1].get("kind") != "ReturnStmt" or _ref(returned) != returned_id:
            continue
        (inner,) = _parts(closure_body, "CXXTryStmt")
        inner_body, inner_catch = _parts(inner, "CompoundStmt", "CXXCatchStmt")
        (ret,) = _parts(inner_body, "ReturnStmt")
        (call,) = _parts(ret, "CallExpr")
        (callback,) = _parts(call, "ImplicitCastExpr")
        if _ref(callback) != arg.get("id"):
            continue
        branch, rethrow = _parts(_catch_all(inner_catch), "IfStmt", "CXXThrowExpr")
        condition, seal = _parts(branch, "ImplicitCastExpr", "ReturnStmt")
        if (
            not children(rethrow)
            and _minus_one_return(seal)
            and _ref(condition) in constants
        ):
            results[name] = bool(constants[_ref(condition)])
    return results


def _measure_guards(
    function: Node,
    constants: dict[str, int],
    tls: dict[str, str],
) -> Iterator[tuple[str, int]]:
    params = {n["id"] for n in children(function) if n.get("kind") == "ParmVarDecl"}
    body = next(
        node for node in children(function) if node.get("kind") == "CompoundStmt"
    )
    locals_ = [
        n
        for n in walk(body)
        if n.get("kind") == "VarDecl" and n.get("storageClass") == "static"
    ]
    for local in locals_:
        nested = list(walk(local))
        if not any(_direct_call(row, params) for row in nested):
            continue
        for row in nested:
            value = _seal_in_catch(row, constants)
            if value is not None:
                yield "guard-seals", value
        statements = children(body)
        if not statements or statements[0].get("kind") != "IfStmt":
            continue
        branch = children(statements[0])
        if len(branch) == 2 and branch[1].get("kind") == "ReturnStmt":
            value = _constant_test(branch[0], constants, "&&")
            if value is not None and any(
                row.get("kind") == "CXXMemberCallExpr"
                and children(row)
                and children(row)[0].get("name") == "load"
                for row in walk(branch[0])
            ):
                yield "guard-bypasses", value
    for node in walk(body):
        if node.get("kind") != "ArraySubscriptExpr" or len(children(node)) != 2:
            continue
        array, index = children(node)
        index = _operand(index)
        if _ref(array) not in tls or index.get("kind") != "ConditionalOperator":
            continue
        flag, same, slot = children(index)
        value = constants.get(_ref(flag))
        if (
            value is not None
            and _operand(same).get("value") == "0"
            and _ref(slot) in params
        ):
            yield "guard-shares-reentry-slot", value


def _measure_registrations(
    function: Node,
    constants: dict[str, int],
    tls: dict[str, str],
) -> Iterator[tuple[str, int]]:
    for node in walk(function):
        if node.get("kind") != "IfStmt" or len(children(node)) != 2:
            continue
        condition, effect = children(node)
        if effect.get("kind") != "BinaryOperator" or effect.get("opcode") != "=":
            continue
        target, value = children(effect)
        if target.get("kind") != "MemberExpr" or not children(target):
            continue
        if _ref(children(target)[0]) not in tls or not _ref(value):
            continue
        control = constants.get(_ref(condition))
        if control is not None:
            yield "tls-registration-enabled", control
        else:
            mask = _constant_test(condition, constants, "&")
            if mask is not None:
                yield "tls-registration-mask", mask


def _measure_callback_flags(
    function: Node,
    nodes: list[Node],
    constants: dict[str, int],
    tls: dict[str, str],
) -> Iterator[tuple[str, int]]:
    referenced_tls = {_ref(row) for row in walk(function)} & tls.keys()
    types = {tls[var] for var in referenced_tls}
    for record in nodes:
        if (
            record.get("kind") != "CXXRecordDecl"
            or not record.get("completeDefinition")
            or not any(
                ty == record.get("name") or ty.endswith("::" + record.get("name", ""))
                for ty in types
            )
        ):
            continue
        for dtor in children(record):
            if dtor.get("kind") != "CXXDestructorDecl":
                continue
            for branch in walk(dtor):
                if branch.get("kind") != "IfStmt" or len(children(branch)) != 2:
                    continue
                condition, call = children(branch)
                value = _constant_test(condition, constants, "&&")
                if value is None or call.get("kind") != "CallExpr":
                    continue
                left = _operand(children(condition)[1])
                callee = _operand(children(call)[0])
                if left.get("kind") == callee.get("kind") == "MemberExpr" and left.get(
                    "referencedMemberDecl"
                ) == callee.get("referencedMemberDecl"):
                    yield "tls-callback-delivery", value


def provider_flags(
    nodes: list[Node],
    exports: dict[str, Node],
    imports: set[str],
) -> dict[tuple[str, str], int]:
    constants = constant_vars(nodes)
    if not constants:
        return {}
    tls = {
        n["id"]: n.get("type", {}).get(
            "desugaredQualType", n.get("type", {}).get("qualType", "")
        )
        for n in nodes
        if n.get("kind") == "VarDecl" and n.get("tls")
    }
    result = {}
    for export, function in exports.items():
        rows = []
        if {"__cxa_guard_acquire", "__cxa_guard_release"} <= imports:
            rows.extend(_measure_guards(function, constants, tls))
        if {"__cxa_thread_atexit", "__cxa_thread_atexit_impl"} & imports:
            rows.extend(_measure_registrations(function, constants, tls))
            rows.extend(_measure_callback_flags(function, nodes, constants, tls))
        for name, value in rows:
            if {other for key, other in rows if key == name} == {value}:
                result[export, name] = value
    return result
