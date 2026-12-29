# SPDX-License-Identifier: Apache-2.0
"""Bound source observations on placement destruction and virtual deletion."""

from __future__ import annotations

from collections.abc import Iterator

from abicheck.buildsource.source_extractors.clang_member_pointer import _ref
from abicheck.buildsource.source_extractors.clang_variadic_selectors import _operand
from abicheck.model.elf_facts import ElfMetadata
from abiforge.checkers.sysv_contextual_control import evaluate
from abiforge.checkers.sysv_contextual_guards import Node, children, constant_vars, walk


def _one(node: Node) -> Node:
    return children(node)[0] if len(children(node)) == 1 else {}


def _type(node: Node) -> str:
    types = node.get("type", {})
    return types.get("desugaredQualType", types.get("qualType", ""))


def _returns_new(function: Node) -> Node:
    returned = [row for row in walk(function) if row.get("kind") == "ReturnStmt"]
    allocation = _operand(_one(returned[0])) if len(returned) == 1 else {}
    return allocation if allocation.get("kind") == "CXXNewExpr" else {}


def _placement_arg(record: Node) -> str:
    ctors = [
        node
        for node in children(record)
        if node.get("kind") == "CXXConstructorDecl" and not node.get("isImplicit")
    ]
    if len(ctors) != 1:
        return ""
    params = [p for p in children(ctors[0]) if p.get("kind") == "ParmVarDecl"]
    if len(params) != 1 or _type(params[0]) != "bool":
        return ""
    fields = [
        node["anyInit"]["id"]
        for node in children(ctors[0])
        if node.get("kind") == "CXXCtorInitializer"
        and node.get("anyInit", {}).get("kind") == "FieldDecl"
        and _ref(_one(node)) == params[0]["id"]
    ]
    return fields[0] if len(fields) == 1 else ""


def _placement_effect(
    exports: dict[str, Node],
    records: list[Node],
    constants: dict[str, int],
    elf: ElfMetadata,
) -> Iterator[tuple[tuple[str, str], str]]:
    for factory, function in exports.items():
        allocation = _returns_new(function)
        if not allocation.get("isPlacement"):
            continue
        ctor = next(
            (n for n in children(allocation) if n.get("kind") == "CXXConstructExpr"), {}
        )
        initial = _one(ctor)
        if initial.get("kind") != "CXXBoolLiteralExpr":
            continue
        possible = [node for node in records if node.get("name") == _type(ctor)]
        if len(possible) != 1 or not (field := _placement_arg(possible[0])):
            continue
        destructors = [
            n
            for n in children(possible[0])
            if n.get("kind") == "CXXDestructorDecl"
            and n.get("mangledName") in elf.symbol_aliases
        ]
        if len(destructors) != 1:
            continue
        body = [n for n in children(destructors[0]) if n.get("kind") == "CompoundStmt"]
        if len(body) != 1 or _one(body[0]).get("kind") != "IfStmt":
            continue
        branch = children(_one(body[0]))
        if len(branch) != 2 or branch[1].get("kind") != "CallExpr":
            continue
        if not any(n.get("referencedMemberDecl") == field for n in walk(branch[0])):
            continue
        call = children(branch[1])
        if len(call) != 2 or not (
            effect := _operand(call[0]).get("referencedDecl", {}).get("name")
        ):
            continue
        value = evaluate(call[1], {})
        placement = evaluate(branch[0], constants | {field: int(initial["value"])})
        heap = evaluate(branch[0], constants | {field: 1 - int(initial["value"])})
        if placement is not None and heap == 1 and value is not None:
            yield (
                (factory, "placement-cleanup"),
                (
                    f"destructor calls {effect}({value})"
                    if placement
                    else f"destructor skips {effect}({value}) on the placement route"
                ),
            )


def _deletion_effect(
    function: Node,
    constants: dict[str, int],
    private: set[str],
) -> str:
    params = [n["id"] for n in children(function) if n.get("kind") == "ParmVarDecl"]
    if len(params) != 2:
        return ""
    for node in walk(function):
        if node.get("kind") != "IfStmt" or len(children(node)) != 3:
            continue
        control, deferred, immediate = children(node)
        passed = evaluate(control, constants)
        if passed is None:
            continue
        ends = [
            children(branch)[-1] for branch in (deferred, immediate) if children(branch)
        ]
        if len(ends) != 2:
            continue
        assignment, call = ends
        a, b = children(assignment), children(call)
        if (
            assignment.get("opcode") == "="
            and len(a) == 2
            and _ref(a[0]) in private
            and _ref(a[1]) == params[0]
            and call.get("kind") == "CallExpr"
            and len(b) == 2
            and _ref(b[1]) == params[0]
            and _operand(b[0]).get("referencedDecl", {}).get("name")
            == "operator delete"
            and _operand(b[0]).get("referencedDecl", {}).get("kind") == "FunctionDecl"
        ):
            return (
                "retains the pointer for later deallocation"
                if passed
                else "calls global operator delete immediately"
            )
    return ""


def destructor_paths(
    nodes: list[Node],
    exports: dict[str, Node],
    elf: ElfMetadata,
) -> dict[tuple[str, str], str]:
    constants = constant_vars(nodes)
    records = [
        node
        for node in nodes
        if node.get("kind") == "CXXRecordDecl" and node.get("completeDefinition")
    ]
    rows = dict(_placement_effect(exports, records, constants, elf))
    private = {
        node["id"]
        for node in nodes
        if node.get("kind") == "VarDecl"
        and node.get("mangledName", "").startswith(("_ZL", "_ZN12_GLOBAL__N_1"))
    }
    if not any(
        allocation and not allocation.get("isPlacement")
        for node in exports.values()
        if (allocation := _returns_new(node))
    ):
        return rows
    for node in nodes:
        symbol = node.get("mangledName", "")
        if (
            node.get("kind") == "CXXMethodDecl"
            and node.get("name") == "operator delete"
            and symbol in elf.symbol_aliases
        ):
            result = _deletion_effect(node, constants, private)
            if result:
                rows[symbol, "virtual-deallocation"] = result
    return rows
