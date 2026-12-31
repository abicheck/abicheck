# SPDX-License-Identifier: Apache-2.0
"""Observe bounded histories through a C function with a local unsigned counter.

The fragment takes an unsigned selector and an opaque int payload. It can
return the payload or a small literal. There are no calls, external state
or pointer operations. Histories start at static initialization and contain
at most four calls with selectors 0, 1 or 2.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from itertools import product

from .clang_parameter_effects import _observation_symbol, _type
from .clang_variadic_selectors import Node, _literal, _operand


class _Special(Enum):
    PAYLOAD = "argument[1]"
    WRAPPED = "wrapped unsigned value"


_Value = int | _Special


class _OutsideFragment(ValueError):
    pass


def _reference(node: Node) -> str:
    return str(_operand(node).get("referencedDecl", {}).get("id", ""))


def _evaluate(raw: Node, values: dict[str, _Value]) -> _Value:
    node = _operand(raw)
    kind = node.get("kind", "")
    children = node.get("inner", [])
    if kind == "DeclRefExpr":
        return values[_reference(node)]
    if (literal := _literal(node)) is not None and int(literal) <= 32767:
        return int(literal)
    if kind == "ConditionalOperator":
        test, yes, no = children
        return _evaluate(yes if _condition(test, values) else no, values)
    if kind == "BinaryOperator":
        left, right = children
        op = node.get("opcode")
        left_value = _evaluate(left, values)
        if op == "&&" and isinstance(left_value, int):
            return int(bool(left_value) and _condition(right, values))
        right_value = _evaluate(right, values)
        if op == "==" and _Special.PAYLOAD not in (left_value, right_value):
            return int(left_value == right_value)
        if op == "-" and _type(node) == "unsigned int" and right_value == 1:
            if isinstance(left_value, int) and 0 <= left_value <= 4:
                # The only underflow is 0u-1u. Its value exceeds every
                # literal admitted by the model on any conforming C target.
                return left_value - 1 if left_value else _Special.WRAPPED
    raise _OutsideFragment


def _condition(node: Node, values: dict[str, _Value]) -> bool:
    value = _evaluate(node, values)
    if not isinstance(value, int):
        raise _OutsideFragment
    return bool(value)


def _evaluate_declaration(decl: Node, values: dict[str, _Value]) -> _Value:
    if decl.get("kind") != "VarDecl" or decl.get("storageClass"):
        raise _OutsideFragment
    decl_type = _type(decl)
    if decl_type not in {"int", "volatile int", "unsigned int", "const unsigned int"}:
        raise _OutsideFragment
    (init,) = decl["inner"]
    value = _evaluate(init, values)
    unsigned = "unsigned" in decl_type
    if value is _Special.WRAPPED and not unsigned:
        raise _OutsideFragment
    if value is _Special.PAYLOAD and unsigned:
        raise _OutsideFragment
    return value


@dataclass(frozen=True)
class _Function:
    selector: str
    payload: str
    counter: str
    body: list[Node]

    def _step(self, stmt: Node, values: dict[str, _Value]) -> None:
        kind = stmt.get("kind")
        children = stmt.get("inner", [])
        if kind == "DeclStmt":
            for decl in children:
                identifier = decl["id"]
                if identifier == self.counter:
                    continue
                values[identifier] = _evaluate_declaration(decl, values)
            return
        if kind == "IfStmt":
            test, statement = children
            if _condition(test, values):
                self._step(statement, values)
            return
        if kind == "CompoundStmt":
            for statement in children:
                self._step(statement, values)
            return
        if kind == "UnaryOperator" and stmt.get("opcode") == "++":
            (operand,) = children
            current = values[self.counter]
            if (
                _reference(operand) == self.counter
                and isinstance(current, int)
                and current < 4
            ):
                values[self.counter] = current + 1
                return
        if kind == "BinaryOperator" and stmt.get("opcode") == "=":
            left, right = children
            if _reference(left) == self.selector:
                value = _evaluate(right, values)
                if value is not _Special.PAYLOAD:
                    values[self.selector] = value
                    return
        raise _OutsideFragment

    def run(self, state: int, selector: int) -> tuple[int, str]:
        values: dict[str, _Value] = {
            self.selector: selector,
            self.payload: _Special.PAYLOAD,
            self.counter: state,
        }
        for stmt in self.body[:-1]:
            self._step(stmt, values)
        (result,) = self.body[-1]["inner"]
        value = _evaluate(result, values)
        state_after = values[self.counter]
        if isinstance(state_after, int) and value is not _Special.WRAPPED:
            return state_after, value.value if isinstance(value, _Special) else str(
                value
            )
        raise _OutsideFragment


def _function(node: Node) -> _Function | None:
    parts = node.get("inner", [])
    bodies = [
        part.get("inner", []) for part in parts if part.get("kind") == "CompoundStmt"
    ]
    if len(bodies) != 1:
        return None
    (body,) = bodies
    if not body or len(body) > 12 or body[-1].get("kind") != "ReturnStmt":
        return None
    counters = [
        variable
        for statement in body
        if statement.get("kind") == "DeclStmt"
        for variable in statement.get("inner", [])
        if variable.get("storageClass") == "static"
    ]
    params = [part.get("id") for part in parts if part.get("kind") == "ParmVarDecl"]
    if len(counters) != 1 or len(params) != 2 or any(not param for param in params):
        return None
    selector, payload = params
    (counter,) = counters
    if (
        _type(counter) != "unsigned int"
        or counter.get("inner")
        or counter.get("tls")
        or not counter.get("id")
    ):
        return None
    return _Function(selector, payload, counter["id"], body)


def collect_scalar_histories(
    root: Node, target_triple: str | None = None
) -> dict[str, dict[str, str]]:
    results: dict[str, dict[str, str]] = {}
    for node in root.get("inner", []):
        symbol = _observation_symbol(node, target_triple)
        if (
            not symbol
            or node.get("kind") != "FunctionDecl"
            or node.get("storageClass") == "static"
            or _type(node) != "int (unsigned int, int)"
            or not any(
                part.get("kind") == "CompoundStmt" for part in node.get("inner", [])
            )
        ):
            continue
        function = _function(node)
        states: dict[tuple[int, ...], int] = {(): 0}
        observations: dict[str, str] = {}
        try:
            if function is None:
                raise _OutsideFragment
            for length in range(1, 5):
                for history in product(range(3), repeat=length):
                    state, result = function.run(states[history[:-1]], history[-1])
                    states[history] = state
                    observations[",".join(map(str, history))] = result
        except (KeyError, ValueError, RecursionError):
            observations = {}
        if results.setdefault(symbol, observations) != observations:
            results[symbol] = {}
    return results
