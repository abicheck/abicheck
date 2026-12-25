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
same_header_body`).

Not fingerprinted, and recorded with an empty string: a body of a toolchain
header, of a template or an instantiation, of a function local to another body,
and one the compiler wrote.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ..demangle import demangle
from ..extract.declaration_provenance import is_system_header
from ..model.graph_facts import CONF_HIGH, GraphNode, _decl_node_id
from ..model.source_graph_coverage import HEADER_BODY_ATTR, HEADER_BODY_HASH_ATTR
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

#: Hex digits kept of each hash. Fingerprints are compared for one declaration
#: at a time, so 64 bits leave no realistic collision.
_DIGITS = 16

_BODY_KINDS = frozenset({"CompoundStmt", "CXXTryStmt"})


class FunctionBodies:
    """The bodies of a translation unit, collected one declaration at a time."""

    def __init__(self, found: dict[str, str] | None = None) -> None:
        self.found: dict[str, str] = {} if found is None else found
        self._field_slots: dict[str, str] = {}
        self._system: dict[str, bool] = {}

    def add(self, node: Any, scope: list[str] | None = None) -> None:
        """Record every body under *node*, a declaration found in *scope*."""
        self._index_fields(node)
        self._walk(node, scope or [], "", True)

    def _index_fields(self, node: Any) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            if not isinstance(current, dict):
                continue
            children = current.get("inner") or []
            slot = 0
            for child in children:
                if isinstance(child, dict) and child.get("kind") == "FieldDecl":
                    self._field_slots[str(child.get("id"))] = f"#{slot}"
                    slot += 1
            if _is_scope(current):
                stack.extend(children)

    def _walk(self, node: Any, scope: list[str], file: str, own: bool) -> None:
        if not isinstance(node, dict):
            return
        kind = str(node.get("kind", ""))
        name = str(node.get("name") or "")
        file = _node_file(node, file)
        own = own and not kind.endswith("TemplateDecl")
        if kind in _FUNCTION_DECL_KINDS and _has_function_body(node):
            ident = _function_identity(node, scope)
            if ident and not self.found.get(ident):
                self.found[ident] = (
                    self._fingerprint(node, file) if own and _authored(node) else ""
                )
            own = False
        inner_scope = [*scope, name] if kind in _SCOPE_DECL_KINDS and name else scope
        for child in node.get("inner", []) or []:
            self._walk(child, inner_scope, file, own)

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
        body = parts[0] if len(parts) == 1 else {"kind": "Body", "inner": parts}
        parameters = _param_ids(node)
        return ":".join(
            _subtree_hash(tree, parameters, file=file).rpartition(":")[2][:_DIGITS]
            for tree in (body, self._as_compiled(body))
        )

    def _as_compiled(self, node: Any) -> Any:
        """*node* with members by position and types by what they stand for."""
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
        if isinstance(node.get("inner"), list):
            out["inner"] = [self._as_compiled(child) for child in node["inner"]]
        return out


def _is_scope(node: dict[str, Any]) -> bool:
    kind = str(node.get("kind", ""))
    return kind in _SCOPE_DECL_KINDS or kind in (
        "TranslationUnitDecl",
        "LinkageSpecDecl",
        "RecordDecl",
    )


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


def collect_function_bodies(node: Any) -> dict[str, str]:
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
    local: dict[str, set[str]] = {}
    for identity, fingerprint in sorted(bodies.items()):
        attrs: dict[str, Any] = {HEADER_BODY_ATTR: True}
        if fingerprint:
            attrs[HEADER_BODY_HASH_ATTR] = fingerprint
        if not _mark(graph, identity, attrs) and has_internal_linkage(identity):
            name = (demangle(identity) or "").split("(", 1)[0].rpartition("::")[2]
            local.setdefault(name, set()).add(fingerprint)
    # castxml gives a namespace-scope ``static`` function no linkage name, so its
    # node has the bare one. The body's edges are not on that node: it gets the
    # fingerprint, when one function has the name, and no coverage claim.
    for name, fingerprints in local.items():
        if len(fingerprints) == 1 and (fingerprint := next(iter(fingerprints))):
            _mark(graph, name, {HEADER_BODY_HASH_ATTR: fingerprint})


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
