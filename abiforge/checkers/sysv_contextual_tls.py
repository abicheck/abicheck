# SPDX-License-Identifier: Apache-2.0
"""L4/L5 projections for TLS teardown dependencies."""

from __future__ import annotations

import re
from collections.abc import Iterator

from abicheck.buildsource.call_graph import parse_clang_ast_calls
from abicheck.buildsource.source_extractors.clang_member_pointer import _ref
from abicheck.model.elf_facts import ElfMetadata, SymbolType
from abiforge.checkers.sysv_contextual_control import evaluate, local_value
from abiforge.checkers.sysv_contextual_guards import Node, children, constant_vars, walk

_SYMVER = re.compile(r'".symver ([a-zA-Z_]\w*),(_ZTH\w+)@@?([A-Za-z_][\w.]*)"')


def _body(node: Node) -> list[Node]:
    return next(
        (children(p) for p in children(node) if p.get("kind") == "CompoundStmt"), []
    )


def _tls_vars(nodes: list[Node]) -> set[str]:
    records = {
        node["name"]
        for node in nodes
        if node.get("kind") == "CXXRecordDecl"
        and node.get("name")
        and node.get("definitionData", {}).get("dtor", {}).get("nonTrivial")
    }
    return {
        node["id"]
        for node in nodes
        if node.get("kind") == "VarDecl"
        and node.get("tls")
        and node.get("type", {}).get("qualType", "").split("::")[-1] in records
    }


def _symver_rows(
    nodes: list[Node],
    elf: ElfMetadata,
    tls: set[str],
) -> Iterator[tuple[tuple[str, str], str]]:
    functions = {
        node["mangledName"]: node
        for node in nodes
        if node.get("kind") == "FunctionDecl"
        and node.get("mangledName")
        and _body(node)
    }
    for node in nodes:
        if node.get("kind") != "FileScopeAsmDecl" or len(children(node)) != 1:
            continue
        data = _SYMVER.fullmatch(children(node)[0].get("value", ""))
        if data is None:
            continue
        implementation, hook, version = data.groups()
        if implementation not in functions or not any(
            row.version == version and row.sym_type == SymbolType.FUNC
            for row in elf.symbol_aliases.get(hook, [])
        ):
            continue
        body = _body(functions[implementation])
        if not body or any(
            n.get("kind") == "CallExpr" for statement in body for n in walk(statement)
        ):
            continue
        unconditional = any(
            n.get("kind") == "CStyleCastExpr"
            and n.get("type", {}).get("qualType") == "void"
            and len(children(n)) == 1
            and _ref(children(n)[0]) in tls
            for n in body
        )
        any_use = any(_ref(n) in tls for statement in body for n in walk(statement))
        if unconditional or not any_use:
            yield (
                (f"{hook}@{version}", "tls-aliased-initializer"),
                (
                    "touches nontrivial thread-local object"
                    if unconditional
                    else "does not touch a nontrivial thread-local object"
                ),
            )


def _direct_registrar(function: Node, tls: set[str]) -> bool:
    body = _body(function)
    if not body or len(body) > 4:
        return False
    parameters = {n["id"] for n in children(function) if n.get("kind") == "ParmVarDecl"}
    objects = set()
    for statement in body:
        if statement.get("kind") != "BinaryOperator" or statement.get("opcode") != "=":
            return False
        member, value = children(statement)
        if member.get("kind") != "MemberExpr" or len(children(member)) != 1:
            return False
        obj = _ref(children(member)[0])
        if obj not in tls or _ref(value) not in parameters:
            return False
        objects.add(obj)
    return len(objects) == 1


def _call(node: Node) -> tuple[str, tuple[str, ...]]:
    parts = children(node)
    if node.get("kind") != "CallExpr" or not parts:
        return "", ()
    return _ref(parts[0]), tuple(_ref(arg) for arg in parts[1:])


def _conditional_call(node: Node) -> tuple[Node, str, tuple[str, ...]]:
    parts = children(node)
    if node.get("kind") != "IfStmt" or len(parts) != 2:
        return {}, "", ()
    return parts[0], *_call(parts[1])


def _callback_copy(prefix: list[Node], callback: str) -> bool:
    if not prefix:
        return True
    if len(prefix) != 2:
        return False
    declare, assign = prefix
    if (
        declare.get("kind") != "DeclStmt"
        or len(children(declare)) != 1
        or assign.get("kind") != "BinaryOperator"
        or assign.get("opcode") != "="
        or len(children(assign)) != 2
    ):
        return False
    local = children(declare)[0]
    lhs, rhs = children(assign)
    return (
        local.get("kind") == "VarDecl"
        and len(children(local)) == 1
        and _ref(children(local)[0]) == callback
        and _ref(lhs) == callback
        and _ref(rhs) == local.get("id")
    )


def _schedule(
    function: Node,
    constants: dict[str, int],
    registrars: set[str],
) -> tuple[str, str] | None:
    body = _body(function)
    if len(body) < 4:
        return None
    params = tuple(
        n["id"] for n in children(function) if n.get("kind") == "ParmVarDecl"
    )
    if len(params) != 3 or not _callback_copy(body[:-4], params[1]):
        return None
    left_condition, left, left_args = _conditional_call(body[-3])
    right, right_args = _call(body[-2])
    tail_condition, tail, tail_args = _conditional_call(body[-1])
    if (
        left not in registrars
        or left != tail
        or right != params[0]
        or left_args != right_args
        or right_args != tail_args
        or right_args != params[1:]
    ):
        return None
    values = dict(constants)
    if not local_value(body[-4], values):
        return None
    early = evaluate(left_condition, values)
    late = evaluate(tail_condition, values)
    if (early, late) not in {(1, 0), (0, 1), (0, 0)}:
        return None
    return (
        left,
        "local-before-peer" if early else "peer-before-local" if late else "peer-only",
    )


def tls_paths(
    ast: Node,
    nodes: list[Node],
    exports: dict[str, Node],
    elf: ElfMetadata,
) -> dict[tuple[str, str], str]:
    if not {"__cxa_thread_atexit", "__cxa_thread_atexit_impl"} & {
        row.name for row in elf.imports
    }:
        return {}
    tls = _tls_vars(nodes)
    rows = dict(_symver_rows(nodes, elf, tls))
    if not tls:
        return rows
    functions = {
        n["id"]: n["mangledName"]
        for n in nodes
        if n.get("kind") == "FunctionDecl"
        and n.get("mangledName")
        and _direct_registrar(n, tls)
    }
    if not functions:
        return rows
    constants = constant_vars(nodes)
    candidates = {
        export: row
        for export, function in exports.items()
        if (row := _schedule(function, constants, set(functions))) is not None
    }
    if candidates:
        graph = {(row.caller, row.callee) for row in parse_clang_ast_calls(ast)}
        for export, (registrar, schedule) in candidates.items():
            if (export, functions[registrar]) in graph:
                rows[export, "cross-dso-tls-schedule"] = schedule
    return rows
