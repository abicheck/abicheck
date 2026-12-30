# SPDX-License-Identifier: Apache-2.0
"""Bounded source paths for exception selection, cleanup, and retention."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass

from abicheck.buildsource.source_extractors.clang_member_pointer import _ref
from abicheck.buildsource.source_extractors.clang_variadic_selectors import _operand
from abiforge.checkers.sysv_contextual_control import evaluate, local_value
from abiforge.checkers.sysv_contextual_guards import Node, children, constant_vars, walk


def _body(node: Node) -> list[Node]:
    return next(
        (children(p) for p in children(node) if p.get("kind") == "CompoundStmt"), []
    )


def _one(node: Node) -> Node:
    return children(node)[0] if len(children(node)) == 1 else {}


def _named_call(node: Node, name: str) -> bool:
    return (
        node.get("kind") == "CallExpr"
        and bool(children(node))
        and _operand(children(node)[0]).get("referencedDecl", {}).get("name") == name
    )


def _type(node: Node) -> str:
    obj = node.get("type", {})
    return obj.get("desugaredQualType", obj.get("qualType", ""))


def _cleanup_record(node: Node, *, closed: bool = False) -> bool:
    dtors = [
        item
        for item in children(node)
        if item.get("kind") == "CXXDestructorDecl" and _body(item)
    ]
    fields = {item["id"] for item in children(node) if item.get("kind") == "FieldDecl"}
    if len(dtors) != 1 or len(_body(dtors[0])) != 1:
        return False
    call = _body(dtors[0])[0]
    if call.get("kind") != "CallExpr" or len(children(call)) < 2:
        return False
    callee = _operand(children(call)[0])
    if closed and (
        node.get("bases")
        or not node.get("definitionData", {}).get("isAggregate")
        or len(fields) != 1
        or len(children(call)) != 2
        or _type(callee) != "void (*)(int)"
        or _one(callee).get("kind") != "CXXThisExpr"
        or children(call)[1].get("kind") != "IntegerLiteral"
    ):
        return False
    return callee.get("referencedMemberDecl") in fields


def _throw_type(node: Node, throwables: frozenset[str] | None) -> str:
    if node.get("kind") != "CXXThrowExpr":
        return ""
    value = _one(node)
    name = _type(value)
    if throwables is not None and (
        name not in throwables
        or value.get("kind") != "CXXTemporaryObjectExpr"
        or children(value)
    ):
        return ""
    return name


def _helper_throws(helper: Node, arg: int, throwables: frozenset[str] | None) -> str:
    params = [item for item in children(helper) if item.get("kind") == "ParmVarDecl"]
    body = _body(helper)
    if len(params) != 1 or len(body) != 2 or body[0].get("kind") != "IfStmt":
        return ""
    branch = children(body[0])
    if (
        len(branch) != 2
        or _ref(branch[0]) != params[0]["id"]
        or (throwables is not None and _type(params[0]) != "bool")
    ):
        return ""
    return _throw_type(branch[1] if arg else body[1], throwables)


@dataclass
class _Trace:
    thrown: str = ""
    cleanup: str = "none"


def _body_trace(
    statements: list[Node],
    values: dict[str, int],
    declarations: dict[str, Node],
    cleanups: set[str],
    hook: str,
    *,
    depth: int = 0,
    throwables: frozenset[str] | None = None,
) -> _Trace | None:
    """Follow literal branches of a bounded function with one observable RAII callback."""
    if depth > 8:
        return None
    trace = _Trace()
    armed = False
    for node in statements:
        kind, parts = node.get("kind"), children(node)
        if kind == "IfStmt" and len(parts) == 2:
            passed = evaluate(parts[0], values)
            if passed is None:
                return None
            if not passed:
                continue
            if parts[1].get("kind") != "CompoundStmt":
                return None
            nested = _body_trace(
                children(parts[1]),
                dict(values),
                declarations,
                cleanups,
                hook,
                depth=depth + 1,
                throwables=throwables,
            )
            if nested is None or (nested.cleanup != "none" and trace.cleanup != "none"):
                return None
            if nested.cleanup != "none":
                trace.cleanup = nested.cleanup
            if nested.thrown:
                trace.thrown = nested.thrown
                break
        elif kind == "DeclStmt" and local_value(node, values):
            continue
        elif kind == "DeclStmt" and len(parts) == 1 and _type(parts[0]) in cleanups:
            init = _one(parts[0])
            if init.get("kind") != "InitListExpr" or _ref(_one(init)) != hook or armed:
                return None
            armed = True
        elif thrown := _throw_type(node, throwables):
            trace.thrown = thrown
            break
        elif kind == "CallExpr" and len(parts) == 2 and _ref(parts[0]) in declarations:
            argument = evaluate(parts[1], values)
            if argument is None:
                return None
            trace.thrown = _helper_throws(
                declarations[_ref(parts[0])], argument, throwables
            )
            if not trace.thrown:
                return None
            break
        else:
            return None
    if armed:
        if trace.cleanup != "none":
            return None
        trace.cleanup = "during-unwind" if trace.thrown else "before-throw"
    return trace


def _stores_current_exception(node: Node) -> bool:
    return any(_named_call(item, "current_exception") for item in walk(node)) and any(
        item.get("kind") == "CXXOperatorCallExpr"
        and children(item)
        and _operand(children(item)[0]).get("referencedDecl", {}).get("name")
        == "operator="
        for item in walk(node)
    )


def _retention(
    function: Node,
    constants: dict[str, int],
) -> Iterator[tuple[str, str]]:
    prefix: list[Node] = []
    for node in _body(function):
        if node.get("kind") == "CXXTryStmt":
            break
        if node.get("kind") == "DeclStmt":
            prefix.append(node)
    else:
        return
    branch = [
        item
        for item in walk(node)
        if item.get("kind") == "IfStmt"
        and len(children(item)) == 2
        and _stores_current_exception(children(item)[1])
    ]
    if len(branch) != 1 or not any(
        item.get("kind") == "CXXThrowExpr" for item in walk(node)
    ):
        return
    integer_params = [
        p["id"]
        for p in children(function)
        if p.get("kind") == "ParmVarDecl" and _type(p) == "unsigned int"
    ]
    if len(integer_params) > 1:
        return
    rows = (
        ((0, {integer_params[0]: 0}), (1, {integer_params[0]: 1}))
        if integer_params
        else ((None, {}),)
    )
    for slot, bindings in rows:
        values = constants | bindings
        if not all(local_value(row, values) for row in prefix):
            continue
        condition = children(branch[0])[0]
        enabled = evaluate(condition, values)
        if enabled is None:
            continue
        key = f"retain-selector-{slot}" if slot is not None else "retain-until-drain"
        yield key, "retained" if enabled else "released by exception path"


def _self_pinning(
    function: Node,
    constants: dict[str, int],
) -> str:
    if not any(_named_call(item, "dlclose") for item in walk(function)):
        return ""
    values = dict(constants)
    changes = {}
    pins = None
    closes = None
    for node in _body(function):
        if node.get("kind") == "DeclStmt":
            local_value(node, values)
            part = _one(node)
            initializer = _one(part)
            if (
                not _named_call(initializer, "dlopen")
                or len(children(initializer)) != 3
            ):
                continue
            mode = _ref(children(initializer)[2])
            if mode and mode in changes and values.get(mode, 0) & 4:
                pins = changes[mode]
        if node.get("kind") != "IfStmt" or len(children(node)) != 2:
            continue
        cond, update = children(node)
        test = _operand(cond)
        terms = children(test)
        if (
            test.get("opcode") == "&&"
            and len(terms) == 2
            and any(_named_call(call, "dlclose") for call in walk(terms[1]))
        ):
            closes = evaluate(terms[0], values)
        value = evaluate(cond, values)
        if (
            value is None
            or update.get("kind") != "CompoundAssignOperator"
            or update.get("opcode") != "|="
        ):
            continue
        lhs, rhs = children(update)
        # glibc x86-64 RTLD_NOLOAD and RTLD_NODELETE bit values.
        if _ref(lhs) in values and evaluate(rhs, values) == 0x1000:
            changes[_ref(lhs)] = bool(value)
    if (
        pins is not None
        and closes is not None
        and any(part.get("kind") == "CXXThrowExpr" for part in walk(function))
    ):
        return (
            "provider independently pinned at throw"
            if pins or not closes
            else "provider releases self-open before throw"
        )
    return ""


def exception_paths(
    nodes: list[Node],
    exports: dict[str, Node],
    imports: set[str],
    *,
    throwables: frozenset[str] | None = None,
) -> dict[tuple[str, str], str]:
    if "__cxa_throw" not in imports:
        return {}
    constants = constant_vars(nodes)
    if not constants:
        return {}
    functions = {
        n["id"]: n
        for n in nodes
        if n.get("kind") == "FunctionDecl"
        and _body(n)
        and (throwables is None or n.get("storageClass") == "static")
    }
    cleanups = {
        n["name"]
        for n in nodes
        if n.get("kind") == "CXXRecordDecl"
        and n.get("name")
        and _cleanup_record(n, closed=throwables is not None)
    }
    if throwables is not None:
        record_counts = Counter(
            n.get("name")
            for n in nodes
            if n.get("kind") == "CXXRecordDecl" and n.get("completeDefinition")
        )
        cleanups = {name for name in cleanups if record_counts[name] == 1}
    rows = {}
    for export, function in exports.items():
        params = [n["id"] for n in children(function) if n.get("kind") == "ParmVarDecl"]
        if len(params) == 1:
            trace = _body_trace(
                _body(function),
                dict(constants),
                functions,
                cleanups,
                params[0],
                throwables=throwables,
            )
            if trace is not None and trace.thrown:
                rows[export, "exception-type"] = trace.thrown
                rows[export, "exception-cleanup-phase"] = trace.cleanup
        if throwables is not None:
            continue
        for kind, obs in _retention(function, constants):
            rows[export, kind] = obs
        if pinning := _self_pinning(function, constants):
            rows[export, "exception-self-pinning"] = pinning
    return rows
