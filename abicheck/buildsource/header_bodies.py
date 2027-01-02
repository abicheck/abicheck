# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The function bodies one header parse saw in full, and a fingerprint of each.

A body in a public header is compiled into every client that includes it, so
the header pass records which bodies it read (the per-declaration body coverage
of ADR-077 D5) and enough of each body to tell an edited one from the same one
written differently.

A fingerprint has two parts. The first hashes the body as it is written, the
second as it compiles: a data member by its position and a type by what it
stands for. A renamed private member or a new alias for a type moves only the
first part, an added member before the used one only the second, so two bodies
are the same when either part is (:func:`abicheck.model.source_graph_coverage.
same_header_body`). The second leaves out the conversion of a returned value to the
return type: a changed return type is a finding of its own. The value of a private constant and the initial value of a
variable that a body reads are in both parts: nothing else reports them.

A constructor or a destructor that a body runs is written nowhere in it, so the
fingerprints of those follow the body's own.

A body of a template or an instantiation has its own comparison when it is public.
Its fingerprint is marked with :data:`_HELPER` and read only where a public body
calls it. Not fingerprinted, and recorded with an empty string: a body of a
toolchain header, of a function local to another body, and one the compiler wrote.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..demangle import demangle
from ..extract.declaration_provenance import is_system_header
from ..extract.headers.clang.tree_index import TreePaths, shared_tree_index
from ..model.graph_facts import CONF_HIGH, GraphNode, _decl_node_id
from ..model.source_graph_coverage import (
    HEADER_BODY_ATTR,
    HEADER_BODY_HASH_ATTR,
    HEADER_BODY_RUNS_ATTR,
    HEADER_HELPER_HASH_ATTR,
    joined_header_bodies,
)
from ..model.specialization_spelling import split_top_level
from ..name_classification import canonicalize_type_name
from .call_graph import (
    _FUNCTION_DECL_KINDS,
    _SCOPE_DECL_KINDS,
    _function_identity,
    _has_function_body,
)
from .export_obligation_linkage import has_internal_linkage
from .source_extractors.clang_nodes import _node_file, _param_ids, _subtree_hash

if TYPE_CHECKING:
    from ..model.source_graph import SourceGraphSummary

_PROVENANCE = "header_ast_l2"

_SCOPE = re.compile(r"\b\w+::")

#: Hex digits kept of each hash. Fingerprints are compared for one declaration
#: at a time, so 64 bits leave no realistic collision.
_DIGITS = 16

#: Marks the fingerprint of a body that is compared as a helper only.
_HELPER = "~"

#: Ends a body's own fingerprint before those of the bodies it runs unnamed.
_RUNS = "|"

_BODY_KINDS = frozenset({"CompoundStmt", "CXXTryStmt"})

#: What clang puts around a returned value for its return type. A written cast or
#: construction has a kind of its own.
_CONVERSION_KINDS = frozenset(
    {
        "CXXBindTemporaryExpr",
        "CXXConstructExpr",
        "ExprWithCleanups",
        "ImplicitCastExpr",
        "InitListExpr",
        "MaterializeTemporaryExpr",
    }
)


class FunctionBodies:
    """The bodies of a translation unit, collected one declaration at a time."""

    def __init__(self, found: dict[str, str] | None = None) -> None:
        self.found: dict[str, str] = {} if found is None else found
        self._field_slots: dict[str, str] = {}
        self._private_constants: dict[str, dict[str, Any]] = {}
        self._system: dict[str, bool] = {}
        #: Class -> constructor type, or "" for the destructor -> what it runs.
        self._special: dict[str, dict[str, dict[str, str]]] = {}

    def add(self, node: dict[str, Any]) -> None:
        """Record every body under *node*, a declaration outside any scope."""
        self._index_members(node)
        paths = shared_tree_index(node).paths(_FUNCTION_DECL_KINDS)
        self._walk(paths, 0, [], "", "")

    def _index_members(self, node: Any) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            if not isinstance(current, dict):
                continue
            children = current.get("inner") or []
            slot = 0
            private = current.get("tagUsed") == "class"
            for child in children:
                if not isinstance(child, dict):
                    continue
                if child.get("kind") == "FieldDecl":
                    self._field_slots[str(child.get("id"))] = f"#{slot}"
                    slot += 1
                elif child.get("kind") == "AccessSpecDecl":
                    private = child.get("access") != "public"
                elif (
                    child.get("kind") == "VarDecl"
                    and "init" in child
                    and (private or not _is_constant(child))
                ):
                    value = {"inner": child.get("inner") or []}
                    self._private_constants[str(child.get("id"))] = value
                elif child.get("kind") == "EnumDecl" and private:
                    self._private_constants.update(_enumerators(child))
            if _is_scope(current):
                stack.extend(children)

    def _walk(
        self,
        paths: TreePaths,
        position: int,
        scope: list[str],
        file: str,
        own: str | None,
    ) -> None:
        """*own* is the mark of a fingerprint, or None inside another body."""
        node = paths.nodes[position]
        kind = str(node.get("kind", ""))
        name = str(node.get("name") or "")
        file = _node_file(node, file)
        if own is not None and kind.endswith("TemplateDecl"):
            own = _HELPER
        if kind in _FUNCTION_DECL_KINDS and _has_function_body(node):
            ident = _function_identity(node, scope)
            if ident and not self.found.get(ident):
                body = own is not None and _authored(node)
                fingerprint = self._fingerprint(node, file) if body else ""
                if fingerprint:
                    runs = self._runs(node)
                    if kind in ("CXXConstructorDecl", "CXXDestructorDecl"):
                        type_ = _type(node) if kind == "CXXConstructorDecl" else ""
                        self._special.setdefault("::".join(scope), {})[type_] = {
                            ident: fingerprint,
                            **runs,
                        }
                    fingerprint = f"{own}{fingerprint}"
                    if runs:
                        fingerprint += _RUNS + joined_header_bodies(runs)
                self.found[ident] = fingerprint
            own = None
        inner_scope = [*scope, name] if kind in _SCOPE_DECL_KINDS and name else scope
        for child in paths.children(position):
            self._walk(paths, child, inner_scope, file, own)

    def _fingerprint(self, node: dict[str, Any], file: str) -> str:
        system = self._system.get(file)
        if system is None:
            system = self._system[file] = is_system_header(file)
        if system:
            return ""
        parts = [
            child
            for child in node.get("inner") or []
            if isinstance(child, dict)
            and (child.get("kind") in _BODY_KINDS or _written_initializer(child, node))
        ]
        parts += self._constants_read(parts)
        body = parts[0] if len(parts) == 1 else {"kind": "Body", "inner": parts}
        parameters = _param_ids(node)
        return ":".join(
            _subtree_hash(tree, parameters, file=file).rpartition(":")[2][:_DIGITS]
            for tree in (body, self._as_compiled(body))
        )

    def _runs(self, node: dict[str, Any]) -> dict[str, str]:
        """The constructors and destructors in *node*, and those they run."""
        found: dict[str, str] = {}
        stack: list[Any] = [node]
        while stack and self._special:
            current = stack.pop()
            if not isinstance(current, dict):
                continue
            stack.extend(current.get("inner") or [])
            if current.get("kind") in ("CXXConstructExpr", "CXXTemporaryObjectExpr"):
                used = _type(current).removeprefix("const ")
                # An instance is declared in the scope of its template.
                special = self._special.get(used) or self._special.get(
                    _template_name(used), {}
                )
                called = (current.get("ctorType") or {}).get("qualType")
                found |= special.get(str(called), {}) | special.get("", {})
        return found

    def _constants_read(self, parts: list[Any]) -> list[dict[str, Any]]:
        """The initializers of the private constants *parts* read, also through
        another one, each once and in order."""
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        stack = parts[::-1]
        while stack and self._private_constants:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            target = node.get("referencedDecl")
            named = target.get("id") if isinstance(target, dict) else None
            ident = str(named or node.get("referencedMemberDecl"))
            constant = self._private_constants.get(ident)
            if constant is not None and ident not in seen:
                seen.add(ident)
                value = {**constant, "kind": "Constant"}
                found.append(value)
                stack.append(value)
            stack.extend(reversed(node.get("inner") or []))
        return found

    def _as_compiled(self, node: Any, own: bool = True) -> Any:
        """*node* with members by position and types by what they stand for. A
        ``return`` of the function's *own*, not of a lambda, holds the value
        before its conversion to the return type, which has its own finding."""
        if not isinstance(node, dict):
            return node
        out = dict(node)
        slot = self._field_slots.get(str(node.get("referencedMemberDecl")))
        if slot is not None:
            out["name"] = slot
        member = node.get("anyInit")
        if isinstance(member, dict):
            name = self._field_slots.get(str(member.get("id")), member.get("name"))
            out["anyInit"] = {**member, "name": name}
        type_ = node.get("type")
        if isinstance(type_, dict) and type_.get("desugaredQualType"):
            out["type"] = {**type_, "qualType": type_["desugaredQualType"]}
        own = own and node.get("kind") != "LambdaExpr"
        if isinstance(node.get("inner"), list):
            children = node["inner"]
            if own and node.get("kind") == "ReturnStmt":
                children = [_before_conversion(child) for child in children]
            out["inner"] = [self._as_compiled(child, own) for child in children]
        return out


def _before_conversion(value: Any) -> Any:
    """*value* without the steps the compiler adds, or a pair of braces asks for, to give it the return type."""
    while isinstance(value, dict) and value.get("kind") in _CONVERSION_KINDS:
        operands = [
            child
            for child in value.get("inner") or []
            if not isinstance(child, dict) or child.get("kind") != "CXXDefaultArgExpr"
        ]
        if len(operands) != 1:
            break
        value = operands[0]
    return value


def _is_constant(variable: dict[str, Any]) -> bool:
    """A constant has a value a snapshot records; a variable's is not one."""
    type_ = str((variable.get("type") or {}).get("qualType", ""))
    return bool(variable.get("constexpr")) or "const" in type_.split()


def _is_scope(node: dict[str, Any]) -> bool:
    kind = str(node.get("kind", ""))
    return kind in _SCOPE_DECL_KINDS or kind in (
        "TranslationUnitDecl",
        "LinkageSpecDecl",
        "RecordDecl",
    )


def _type(node: dict[str, Any]) -> str:
    type_ = node.get("type") or {}
    return str(type_.get("desugaredQualType") or type_.get("qualType") or "")


def _template_name(spelled: str) -> str:
    """``a::H`` for ``a::H<int>``, and *spelled* when it is no instance."""
    return spelled.partition("<")[0] if spelled.endswith(">") else spelled


def _enumerators(enum: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Id -> the last written initializer and the steps from it."""
    found: dict[str, dict[str, Any]] = {}
    written: list[Any] = []
    steps = 0
    for child in enum.get("inner") or []:
        if not isinstance(child, dict) or child.get("kind") != "EnumConstantDecl":
            continue
        if child.get("inner"):
            written, steps = child["inner"], 0
        found[str(child.get("id"))] = {"value": str(steps), "inner": written}
        steps += 1
    return found


def _authored(node: dict[str, Any]) -> bool:
    return not (node.get("isImplicit") or node.get("explicitlyDefaulted"))


def _offset(position: Any) -> Any:
    return position.get("offset") if isinstance(position, dict) else None


def _written_initializer(child: dict[str, Any], owner: dict[str, Any]) -> bool:
    """Whether *child* is a constructor initializer its author wrote.

    clang also lists the initializers it supplies, placed at the constructor's
    own name. They follow from the members, which have their own comparison.
    """
    if child.get("kind") != "CXXCtorInitializer":
        return False
    values = [v for v in child.get("inner") or [] if isinstance(v, dict)]
    if not values or values[0].get("kind") == "CXXDefaultInitExpr":
        return False
    begin = (values[0].get("range") or {}).get("begin")
    at = _offset(begin)
    return at is None or at != _offset(owner.get("loc"))


def collect_function_bodies(node: dict[str, Any]) -> dict[str, str]:
    """Identity -> fingerprint of every function under *node* with a body.

    A body listed here was walked in full by the call and reference walks, so
    the absence of an edge from it is a verified zero. The identity lands on the
    same ``decl://`` node as the body's edges. An empty fingerprint means the
    body was seen but is not compared.
    """
    bodies = FunctionBodies()
    bodies.add(node)
    return bodies.found


def mark_seen_bodies(graph: SourceGraphSummary, bodies: Mapping[str, str]) -> None:
    """Record each body on its already seeded ``decl://`` node. A declaration
    with no node has no public role and no edge, so it can carry no
    body-dependent finding; it is not minted just to hold the mark."""
    local: dict[str, dict[str, str]] = {}
    public = {n.id for n in graph.nodes if n.attrs.get("visibility")}
    for identity, fingerprint in sorted(bodies.items()):
        attrs: dict[str, Any] = {HEADER_BODY_ATTR: True}
        fingerprint, _, runs = fingerprint.partition(_RUNS)
        if runs:
            attrs[HEADER_BODY_RUNS_ATTR] = runs
        if fingerprint.startswith(_HELPER):
            attrs[HEADER_HELPER_HASH_ATTR] = fingerprint.removeprefix(_HELPER)
            fingerprint = ""
        elif fingerprint:
            attrs[HEADER_BODY_HASH_ATTR] = fingerprint
        _mark(graph, identity, attrs)
        # An edge to one of its types mints such a node without the public role.
        if has_internal_linkage(identity) and _decl_node_id(identity) not in public:
            name = (demangle(identity) or "").split("(", 1)[0].rpartition("::")[2]
            if fingerprint:
                local.setdefault(name, {})[identity] = fingerprint
    # castxml gives a namespace-scope ``static`` function no linkage name, so its
    # node has the bare one, which its overloads share. The bodies' edges are not
    # on that node: it gets the fingerprints and no coverage claim.
    for name, fingerprints in local.items():
        attrs = {HEADER_BODY_HASH_ATTR: joined_header_bodies(fingerprints)}
        if not _mark(graph, name, attrs):
            _mark_overloads(graph, name, fingerprints)


def _mark_overloads(
    graph: SourceGraphSummary, name: str, fingerprints: Mapping[str, str]
) -> None:
    """Mark the nodes castxml's overloads of *name* have: each is keyed by its
    scoped signature. One whose types are spelled in another way
    gets what the bodies left over say together."""
    nodes = {
        n.id: _signature(n.id.rpartition("/")[2].partition(":")[2])
        for n in graph.nodes
        if n.kind == "source_decl"
        and n.label == name
        and n.attrs.get("identity") == "unresolved"
    }
    left = dict(fingerprints)
    for identity, fingerprint in fingerprints.items():
        path, types = _signature(demangle(identity) or "")
        found = [
            node
            for node, (scoped, written) in nodes.items()
            if types == written and _omits_scopes(scoped, path)
        ]
        if len(found) == 1:
            _mark(graph, found[0], {HEADER_BODY_HASH_ATTR: fingerprint})
            del nodes[found[0]], left[identity]
    for node, (scoped, _) in nodes.items():
        rest = {
            identity: fingerprint
            for identity, fingerprint in left.items()
            if _omits_scopes(scoped, _signature(demangle(identity) or "")[0])
        }
        if rest:
            _mark(graph, node, {HEADER_BODY_HASH_ATTR: joined_header_bodies(rest)})


def _signature(text: str) -> tuple[list[str], list[str]]:
    """The path and the parameter types of ``n::f(int, n::S const&)``, the types
    without their scopes, which castxml leaves out."""
    head, _, rest = text.partition("(")
    types = split_top_level(rest.removesuffix(")"), ",")
    return head.split("::"), [
        canonicalize_type_name(_SCOPE.sub("", each.strip())) for each in types if each
    ]


def _omits_scopes(written: list[str], full: list[str]) -> bool:
    """Whether *written* is *full* without some of its inner namespaces: castxml
    leaves out the inline ones."""
    rest = iter(full)
    return written[-1:] == full[-1:] and (
        written == full
        or (
            len(written) > 1
            and written[0] == full[0]
            and all(p in rest for p in written)
        )
    )


def _mark(graph: SourceGraphSummary, identity: str, attrs: dict[str, Any]) -> bool:
    node_id = _decl_node_id(identity)
    if not graph.has_node(node_id):
        return False
    graph.add_node(
        GraphNode(
            id=node_id,
            kind="source_decl",
            label=identity,
            provenance=_PROVENANCE,
            confidence=CONF_HIGH,
            attrs=attrs,
        )
    )
    return True
