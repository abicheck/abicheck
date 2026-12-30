# SPDX-License-Identifier: Apache-2.0
"""Select disjoint integer-tag branches of a C variadic dispatcher."""

from __future__ import annotations

from typing import Any

Node = dict[str, Any]
SINGLE_FORMAT_TYPES = {
    '"%d"': "int",
    '"%i"': "int",
    '"%u"': "unsigned int",
    '"%f"': "double",
    '"%g"': "double",
    '"%c"': "int",
}


def _operand(node: Node) -> Node:
    while node.get("kind") in {"ParenExpr", "ImplicitCastExpr"}:
        children = node.get("inner", [])
        if len(children) != 1:
            return {}
        node = children[0]
    return node


def _parameter(node: Node, params: list[str]) -> int | None:
    param = node.get("referencedDecl", {}).get("id")
    return (
        params.index(param)
        if node.get("kind") == "DeclRefExpr" and param and param in params
        else None
    )


def _literal(node: Node) -> str | None:
    node = _operand(node)
    if node.get("kind") == "ConstantExpr" and len(node.get("inner", [])) == 1:
        node = _operand(node["inner"][0])
    value = node.get("value")
    if (
        node.get("kind") != "IntegerLiteral"
        or not isinstance(value, str)
        or not value.isdecimal()
    ):
        return None
    # Common nonnegative int constants avoid wraparound between signed and
    # unsigned selector comparisons.
    return str(int(value)) if len(value) <= 10 and int(value) <= 2**31 - 1 else None


def _equality(test: Node, params: list[str]) -> tuple[int, str] | None:
    args = test.get("inner", [])
    if (
        test.get("kind") == "UnaryOperator"
        and test.get("opcode") == "!"
        and len(args) == 1
    ):
        return _format_equality(_operand(args[0]), params)
    if (
        test.get("kind") != "BinaryOperator"
        or test.get("opcode") != "=="
        or len(args) != 2
    ):
        return None
    left, right = map(_operand, args)
    if left.get("kind") == "IntegerLiteral":
        left, right = right, left
    index, value = _parameter(left, params), _literal(right)
    if value == "0" and left.get("kind") == "CallExpr":
        return _format_equality(left, params)
    return (index, value) if index is not None and value is not None else None


def format_literal(node: Node) -> str:
    node = _operand(node)
    value = node.get("value", "")
    return (
        value
        if node.get("kind") == "StringLiteral" and value in SINGLE_FORMAT_TYPES
        else ""
    )


def _format_equality(test: Node, params: list[str]) -> tuple[int, str] | None:
    args = test.get("inner", [])
    if test.get("kind") != "CallExpr" or len(args) != 3:
        return None
    callee, left, right = map(_operand, args)
    if callee.get("referencedDecl", {}).get("name") != "__builtin_strcmp":
        return None
    if left.get("kind") == "StringLiteral":
        left, right = right, left
    index, value = _parameter(left, params), format_literal(right)
    return (index, value) if index is not None and value else None


def _pure_function_initializer(decl: Node) -> bool:
    return all(
        (ref := _operand(expr)).get("kind") == "DeclRefExpr"
        and ref.get("referencedDecl", {}).get("kind") == "FunctionDecl"
        for expr in decl.get("inner", [])
    )


def _fallback(stmts: list[Node]) -> bool:
    return (
        bool(stmts)
        and stmts[-1].get("kind") == "ReturnStmt"
        and all(stmt.get("kind") == "CallExpr" for stmt in stmts[:-1])
    )


def _switch_cases(
    prefix: list[Node], rest: list[Node], params: list[str]
) -> dict[str, list[Node]]:
    args = rest[0].get("inner", [])
    if len(args) != 2 or args[1].get("kind") != "CompoundStmt":
        return {}
    index = _parameter(_operand(args[0]), params)
    if index is None:
        return {}
    branches: dict[str, list[Node]] = {}
    has_default = False
    for case in args[1].get("inner", []):
        children = case.get("inner", [])
        if case.get("kind") == "DefaultStmt" and len(children) == 1 and not has_default:
            default = children[0]
            has_default = _fallback(
                default.get("inner", [])
                if default.get("kind") == "CompoundStmt"
                else [default]
            )
            if not has_default:
                return {}
            continue
        if (
            case.get("kind") != "CaseStmt"
            or len(children) != 2
            or children[1].get("kind") != "CompoundStmt"
        ):
            return {}
        value = _literal(children[0])
        branch = children[1].get("inner", [])
        label = f"{index}:{value}"
        if (
            value is None
            or label in branches
            or not branch
            or branch[-1].get("kind") != "ReturnStmt"
        ):
            return {}
        branches[label] = [*prefix, *branch]
    return branches if (has_default and len(rest) == 1) or _fallback(rest[1:]) else {}


def selector_branches(stmts: list[Node], params: list[str]) -> dict[str, list[Node]]:
    """Read disjoint if guards or non-fallthrough cases on one fixed parameter."""
    first = next(
        (
            i
            for i, stmt in enumerate(stmts)
            if stmt.get("kind") in {"IfStmt", "SwitchStmt"}
        ),
        len(stmts),
    )
    prefix, rest = stmts[:first], stmts[first:]
    # Permit a common local va_list declaration and the va_start call that
    # the read checker verifies. Initializers could mutate the selector before
    # it is tested and would make the incoming parameter value ambiguous.
    if any(
        stmt.get("kind") not in {"DeclStmt", "CallExpr"}
        or (
            stmt.get("kind") == "DeclStmt"
            and any(
                not _pure_function_initializer(decl) for decl in stmt.get("inner", [])
            )
        )
        for stmt in prefix
    ):
        return {}
    if rest and rest[0].get("kind") == "SwitchStmt":
        return _switch_cases(prefix, rest, params)
    return _if_branches(prefix, rest, params)


def _if_branches(
    prefix: list[Node], rest: list[Node], params: list[str]
) -> dict[str, list[Node]]:
    branches: dict[str, list[Node]] = {}
    selector: int | None = None
    while rest and rest[0].get("kind") == "IfStmt":
        guard, *following = rest
        args = guard.get("inner", [])
        if len(args) not in {2, 3}:
            return {}
        test, matched, *otherwise = args
        equal = _equality(_operand(test), params)
        if equal is None or matched.get("kind") != "CompoundStmt":
            return {}
        index, value = equal
        branch = matched.get("inner", [])
        label = f"{index}:{value}"
        if (
            (selector is not None and selector != index)
            or label in branches
            or not branch
            or branch[-1].get("kind") != "ReturnStmt"
        ):
            return {}
        selector = index
        branches[label] = [*prefix, *branch]
        if otherwise:
            if following:
                return {}
            tail = otherwise[0]
            rest = (
                tail.get("inner", []) if tail.get("kind") == "CompoundStmt" else [tail]
            )
        else:
            rest = following
    # The fallthrough stays outside the modeled selectors. Require a terminal
    # return so a fallthrough cannot reach another read represented as a case.
    return branches if _fallback(rest) else {}
