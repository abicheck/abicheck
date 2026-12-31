# SPDX-License-Identifier: Apache-2.0
"""Bounded, path-sensitive direct calls on parameters of exported C functions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .clang_nodes import _c_linkage_name, _has_asm_label
from .clang_variadic_selectors import _literal, _operand, _parameter

Node = dict[str, Any]
Selector = tuple[int, str]
_LIBRARY_CALLS = {"free", "memset"}
_SCALARS = {"int", "unsigned int", "long", "unsigned long"}
_READS = {"DeclRefExpr", "IntegerLiteral"}


class _Unsupported(ValueError):
    """This body cannot be summarized with the bounded call model."""


def _observation_symbol(node: Node, target_triple: str | None) -> str | None:
    """Join decorated C definitions to header names, keeping explicit asm labels."""
    raw = node.get("mangledName")
    if not isinstance(raw, str) or not raw:
        return None
    if _has_asm_label(node):
        return raw
    return _c_linkage_name(node, target_triple) or raw


def _type(node: Node) -> str:
    types = node.get("type", {})
    spelling = types.get("desugaredQualType", types.get("qualType", ""))
    return spelling if isinstance(spelling, str) else ""


@dataclass
class _Body:
    params: list[Node]
    builtin_ids: set[str]

    def parameter(self, node: Node) -> int | None:
        return _parameter(_operand(node), [p["id"] for p in self.params])

    def test(self, node: Node) -> bool | Selector:
        node = _operand(node)
        if (literal := _literal(node)) is not None:
            return literal != "0"
        if node.get("kind") == "BinaryOperator" and node.get("opcode") == "==":
            left, right = map(_operand, node["inner"])
            if left.get("kind") == "IntegerLiteral":
                left, right = right, left
            index, value = self.parameter(left), _literal(right)
            if (
                index is not None
                and value is not None
                and _type(self.params[index]) in _SCALARS
            ):
                return index, value
        raise _Unsupported

    def follows(self, condition: Node, selector: Selector | None) -> bool:
        test = self.test(condition)
        return test if isinstance(test, bool) else test == selector

    def size(self, node: Node, selector: Selector | None) -> str:
        node = _operand(node)
        if (literal := _literal(node)) is not None:
            return literal
        if (index := self.parameter(node)) is not None and _type(
            self.params[index]
        ) in _SCALARS:
            return f"parameter[{index}]"
        if node.get("kind") == "ConditionalOperator":
            condition, yes, no = node["inner"]
            return self.size(yes if self.follows(condition, selector) else no, selector)
        if node.get("kind") == "BinaryOperator" and node.get("opcode") == "+":
            left, right = (self.size(child, selector) for child in node["inner"])
            if left.isdecimal() and right.isdecimal():
                raise _Unsupported
            if left.isdecimal():
                left, right = right, left
            if (
                left.startswith("parameter[")
                and " + " not in left
                and right.isdecimal()
            ):
                return left if right == "0" else f"{left} + {right}"
        raise _Unsupported

    def call(self, expr: Node, selector: Selector | None, effects: list[str]) -> None:
        callee, *args = map(_operand, expr.get("inner", []))
        ref = callee.get("referencedDecl", {})
        if (index := self.parameter(callee)) is not None and "(*" in _type(
            self.params[index]
        ):
            if all(arg.get("kind") in _READS for arg in args):
                effects.append(f"invoke callback parameter[{index}]")
                return
        if ref.get("id") in self.builtin_ids and args:
            name = ref["name"]
            destination = self.parameter(args[0])
            if name == "free" and len(args) == 1 and args[0].get("kind") in _READS:
                if destination is not None:
                    effects.append(f"call free on parameter[{destination}]")
                return
            if (
                name == "memset"
                and len(args) == 3
                and destination is not None
                and _literal(args[1]) is not None
            ):
                size = self.size(args[2], selector)
                if size != "0":
                    effects.append(
                        f"call memset on parameter[{destination}] with length {size}"
                    )
                return
        raise _Unsupported

    def expression(
        self, node: Node, selector: Selector | None, effects: list[str]
    ) -> None:
        node = _operand(node)
        kind = node.get("kind")
        if kind in _READS:
            return
        if kind == "UnaryOperator" and node.get("opcode") == "*":
            (operand,) = node["inner"]
            if _operand(operand).get("kind") == "DeclRefExpr":
                return
        if kind == "CallExpr":
            self.call(node, selector, effects)
            return
        if kind == "BinaryOperator" and node.get("opcode") == "=":
            left, right = node["inner"]
            if left.get("referencedDecl", {}).get("kind") == "VarDecl":
                self.expression(right, selector, effects)
                return
        raise _Unsupported

    def statements(
        self, statements: list[Node], selector: Selector | None, effects: list[str]
    ) -> None:
        for i, stmt in enumerate(statements):
            kind = stmt.get("kind")
            children = stmt.get("inner", [])
            if kind == "DeclStmt":
                for decl in children:
                    if decl.get("kind") != "VarDecl" or decl.get("storageClass"):
                        raise _Unsupported
                    for expr in decl.get("inner", []):
                        self.expression(expr, selector, effects)
            elif kind == "IfStmt":
                condition, yes, *otherwise = children
                branch = [yes] if self.follows(condition, selector) else otherwise
                self.statements(branch, selector, effects)
            elif kind == "CompoundStmt":
                self.statements(children, selector, effects)
            elif kind == "ReturnStmt" and i == len(statements) - 1:
                for expr in children:
                    self.expression(expr, selector, effects)
            else:
                self.expression(stmt, selector, effects)

    def summarize(self, body: list[Node]) -> dict[str, str]:
        if not body or body[-1].get("kind") != "ReturnStmt":
            raise _Unsupported
        pending = list(body[:-1])
        selectors: set[Selector] = set()
        visited = 0
        while pending:
            node = pending.pop()
            visited += 1
            if visited > 256 or node.get("kind") == "ReturnStmt":
                raise _Unsupported
            if node.get("kind") in {"IfStmt", "ConditionalOperator"}:
                test = self.test(node["inner"][0])
                if isinstance(test, tuple):
                    selectors.add(test)
            pending.extend(node.get("inner", []))
        if len({index for index, _ in selectors}) > 1 or len(selectors) > 8:
            raise _Unsupported
        results: dict[str, str] = {}
        for selector in [None, *sorted(selectors)]:
            effects: list[str] = []
            self.statements(body, selector, effects)
            key = "" if selector is None else f"{selector[0]}:{selector[1]}"
            result = "; ".join(effects) or "no modeled direct calls"
            if selector is None or result != results[""]:
                results[key] = result
        return results


def collect_parameter_effects(
    root: Node, target_triple: str | None = None
) -> dict[str, dict[str, str]]:
    """Record direct-call summaries or an explicit unsupported definition."""
    functions = [
        node for node in root.get("inner", []) if node.get("kind") == "FunctionDecl"
    ]
    definitions = [
        (node, part.get("inner", []))
        for node in functions
        for part in node.get("inner", [])
        if part.get("kind") == "CompoundStmt"
    ]
    replaced_builtins = {node.get("name") for node, _ in definitions}
    builtin_ids = {
        identifier
        for node in functions
        if node.get("name") in _LIBRARY_CALLS - replaced_builtins
        and isinstance(identifier := node.get("id"), str)
        and any(part.get("kind") == "BuiltinAttr" for part in node.get("inner", []))
    }
    results: dict[str, dict[str, str]] = {}
    for node, body in definitions:
        symbol = _observation_symbol(node, target_triple)
        if node.get("storageClass") == "static" or not symbol:
            continue
        params = [
            part for part in node.get("inner", []) if part.get("kind") == "ParmVarDecl"
        ]
        if not any("*" in _type(param) for param in params):
            continue
        try:
            summary = _Body(params, builtin_ids).summarize(body)
        except (KeyError, ValueError, RecursionError):
            summary = {}
        if results.setdefault(symbol, summary) != summary:
            results[symbol] = {}
    return results
