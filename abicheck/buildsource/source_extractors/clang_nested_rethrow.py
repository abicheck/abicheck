# SPDX-License-Identifier: Apache-2.0
"""Read bounded typed throws and cleanup callbacks from a retained C++ entry."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from ..source_abi_payload import EXCEPTION_CALLBACK_SCHEDULE
from .clang_member_pointer import _nodes, _ref, _single_child
from .clang_tls_first_return import _local_body
from .clang_tls_teardown import _OPAQUE, _member, _type
from .clang_variadic_selectors import Node, _literal, _operand


def _typed_binding(record: Node, fields: tuple[str, ...]) -> list[Node]:
    members = [
        node for node in record.get("inner", []) if node.get("kind") == "FieldDecl"
    ]
    if (
        record.get("bases")
        or tuple(map(_type, members)) != fields
        or any(member.get("inner") for member in members)
    ):
        return []
    return members


def _methods(record: Node, kind: str) -> list[Node]:
    return [
        node
        for node in record.get("inner", [])
        if node.get("kind") == kind and not node.get("isImplicit")
    ]


def _guard(record: Node) -> bool:
    fields = _typed_binding(record, ("void (*)(int)", "int"))
    destructors = _methods(record, "CXXDestructorDecl")
    if (
        not fields
        or len(destructors) != 1
        or destructors[0].get("virtual")
        or not record.get("definitionData", {}).get("isAggregate")
    ):
        return False
    body = _local_body(destructors[0])
    if len(body) != 1 or body[0].get("kind") != "IfStmt":
        return False
    branch = body[0].get("inner", [])
    return (
        len(branch) == 2
        and _member(branch[0]) == fields[0]["id"]
        and branch[1].get("kind") == "CallExpr"
        and [_member(arg) for arg in branch[1]["inner"]]
        == [member["id"] for member in fields]
    )


def _factory(function: Node, record: Node, getters: dict[str, Node]) -> str | None:
    fields = _typed_binding(record, ("int",))
    if (
        not fields
        or function.get("storageClass") != "static"
        or _methods(record, "CXXDestructorDecl")
        or _methods(record, "CXXConstructorDecl")
    ):
        return None
    accessors = [
        method
        for method in _methods(record, "CXXMethodDecl")
        if method.get("virtual") and _type(method) == "int () const"
    ]
    if len(accessors) != 1 or len(_methods(record, "CXXMethodDecl")) != 1:
        return None
    getter = getters.get(accessors[0]["id"], accessors[0])
    getter_body = _local_body(getter)
    member = fields[0]["id"]
    if (
        len(getter_body) != 1
        or getter_body[0].get("kind") != "ReturnStmt"
        or _member(_single_child(getter_body[0])) != member
    ):
        return None
    params = [
        node for node in function.get("inner", []) if node.get("kind") == "ParmVarDecl"
    ]
    body = _local_body(function)
    if (
        len(params) != 1
        or _type(params[0]) != "int"
        or len(body) != 3
        or [node.get("kind") for node in body]
        != ["DeclStmt", "BinaryOperator", "ReturnStmt"]
    ):
        return None
    local = _single_child(body[0])
    init, returned = _single_child(local), _single_child(body[2])
    assigned = body[1].get("inner", [])
    if (
        local.get("kind") != "VarDecl"
        or local.get("storageClass")
        or _type(local) != record["name"]
        or init.get("kind") != "CXXConstructExpr"
        or init.get("inner")
        or body[1].get("opcode") != "="
        or len(assigned) != 2
        or assigned[0].get("kind") != "MemberExpr"
        or assigned[0].get("referencedMemberDecl") != member
        or _ref(_single_child(assigned[0])) != local["id"]
        or _ref(assigned[1]) != params[0]["id"]
        or returned.get("kind") != "CXXConstructExpr"
        or _ref(_single_child(returned)) != local["id"]
    ):
        return None
    return getter.get("name")


def _new_payload(throw: Node, factory: str) -> str | None:
    call = _single_child(throw)
    parts = call.get("inner", [])
    if call.get("kind") != "CallExpr" or len(parts) != 2 or _ref(parts[0]) != factory:
        return None
    literal = _literal(parts[1])
    return literal if literal is not None and 0 <= int(literal) < 32768 else None


@dataclass
class _Catch:
    factory: str
    payload: str
    hook: str
    guards: set[str]
    selector: str
    mode: int
    events: list[str] = field(default_factory=list)
    escaping: str | None = None

    def _token(self, statement: Node) -> str | None:
        variable = _single_child(statement)
        init = _single_child(variable)
        args = init.get("inner", [])
        if (
            variable.get("kind") != "VarDecl"
            or variable.get("storageClass")
            or _type(variable) not in self.guards
            or init.get("kind") != "InitListExpr"
            or len(args) != 2
            or _ref(args[0]) != self.hook
        ):
            return None
        token = _literal(args[1])
        return token if token is not None and 0 <= int(token) < 32768 else None

    def walk(self, statements: list[Node], *, depth: int = 0) -> bool:
        if depth > 12 or len(statements) > 16:
            return False
        local_guards = []
        for stmt in statements:
            if self.escaping is not None:
                break
            kind = stmt.get("kind")
            if kind == "DeclStmt":
                token = self._token(stmt)
                if token is None:
                    return False
                local_guards.append(token)
            elif kind == "CompoundStmt":
                if not self.walk(list(stmt.get("inner", [])), depth=depth + 1):
                    return False
            elif kind == "CXXThrowExpr":
                self.escaping = (
                    _new_payload(stmt, self.factory)
                    if stmt.get("inner")
                    else self.payload
                )
                if self.escaping is None:
                    return False
            elif kind == "IfStmt":
                parts = stmt.get("inner", [])
                if len(parts) != 2 or parts[1].get("kind") == "DeclStmt":
                    return False
                test = _operand(parts[0])
                operands = test.get("inner", [])
                if (
                    test.get("kind") != "BinaryOperator"
                    or test.get("opcode") != "&"
                    or len(operands) != 2
                    or _ref(operands[0]) != self.selector
                ):
                    return False
                mask = _literal(operands[1])
                if mask is None or not 0 < int(mask) < 2**32:
                    return False
                if self.mode & int(mask) and not self.walk([parts[1]], depth=depth + 1):
                    return False
            else:
                return False
        phase = "unwind" if self.escaping is not None else "normal"
        self.events.extend(f"{token}/{phase}" for token in reversed(local_guards))
        return True


def _observation(
    function: Node,
    functions: dict[str, Node],
    records: dict[str, Node],
    getters: dict[str, Node],
    globals_: dict[str, str],
    guards: set[str],
) -> str | None:
    params = [
        node for node in function.get("inner", []) if node.get("kind") == "ParmVarDecl"
    ]
    body = _local_body(function)
    if (
        len(params) != 1
        or _type(params[0]) != "void (*)(int)"
        or len(body) != 1
        or body[0].get("kind") != "CXXTryStmt"
    ):
        return None
    parts = body[0].get("inner", [])
    if len(parts) != 2 or parts[1].get("kind") != "CXXCatchStmt":
        return None
    initial = _single_child(parts[0])
    handler = parts[1].get("inner", [])
    if (
        parts[0].get("kind") != "CompoundStmt"
        or initial.get("kind") != "CXXThrowExpr"
        or len(handler) != 2
        or handler[0].get("kind") != "VarDecl"
        or handler[1].get("kind") != "CompoundStmt"
    ):
        return None
    caught = _type(handler[0])
    typename = caught.removeprefix("const ").removesuffix(" &")
    record = records.get(typename)
    call = _single_child(initial)
    callee = call.get("inner", [{}])[0]
    factory = functions.get(_ref(callee))
    if caught != f"const {typename} &" or not record or factory is None:
        return None
    getter = _factory(factory, record, getters)
    payload = _new_payload(initial, factory["id"])
    statements = handler[1].get("inner", [])
    if (
        getter is None
        or payload is None
        or not statements
        or statements[0].get("kind") != "DeclStmt"
    ):
        return None
    selector = _single_child(statements[0])
    mode = globals_.get(_ref(_single_child(selector)))
    if (
        mode is None
        or selector.get("kind") != "VarDecl"
        or selector.get("storageClass")
        or _type(selector)
        not in {"unsigned int", "volatile unsigned int", "const unsigned int"}
    ):
        return None
    trace = _Catch(
        factory["id"], payload, params[0]["id"], guards, selector["id"], int(mode)
    )
    if (
        not trace.walk(list(statements[1:]))
        or trace.escaping is None
        or len(trace.events) < 2
    ):
        return None
    return (
        f"{typename}.{getter}()={trace.escaping}; cleanup=[{', '.join(trace.events)}]"
    )


def collect_nested_rethrows(root: Node) -> dict[str, dict[str, str]]:
    """Accept a private selector, typed exception factory and unwinding guard."""
    if not any(
        function.get("kind") == "FunctionDecl"
        and any(stmt.get("kind") == "CXXTryStmt" for stmt in _local_body(function))
        for linkage in root.get("inner", [])
        if linkage.get("kind") == "LinkageSpecDecl" and linkage.get("language") == "C"
        for function in linkage.get("inner", [])
    ):
        return {}
    nodes = [node for node, _ in _nodes(root)]
    if any(node.get("kind") in _OPAQUE for node in nodes):
        return {}
    refs = Counter(_ref(node) for node in nodes if node.get("kind") == "DeclRefExpr")
    functions = {
        node["id"]: node
        for node in nodes
        if node.get("kind") == "FunctionDecl" and _local_body(node)
    }
    records = {}
    for node in root.get("inner", []):
        if (
            node.get("kind") == "CXXRecordDecl"
            and node.get("completeDefinition")
            and node.get("name")
        ):
            if node["name"] in records:
                return {}
            records[node["name"]] = node
    guards = {name for name, record in records.items() if _guard(record)}
    getters = {
        node["previousDecl"]: node
        for node in root.get("inner", [])
        if node.get("kind") == "CXXMethodDecl" and node.get("previousDecl")
    }
    globals_ = {
        node["id"]: literal
        for node in root.get("inner", [])
        if node.get("kind") == "VarDecl"
        and node.get("storageClass") == "static"
        and _type(node)
        in {"unsigned int", "volatile unsigned int", "const unsigned int"}
        and refs[node["id"]] == 1
        and (literal := _literal(_single_child(node))) is not None
        and 0 <= int(literal) < 2**32
    }
    if not guards or not globals_:
        return {}
    result = {}
    for func in functions.values():
        if (
            func.get("name") == func.get("mangledName")
            and (
                trace := _observation(
                    func, functions, records, getters, globals_, guards
                )
            )
            is not None
        ):
            result[func["mangledName"]] = {EXCEPTION_CALLBACK_SCHEDULE: trace}
    return result
