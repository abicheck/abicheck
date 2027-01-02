# SPDX-License-Identifier: Apache-2.0
"""Class-template friendship facts from direct Clang record children."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from ....model.identity import ScopePath
from ..scope_segments import castxml_scope
from .ast_inner import ast_inner

FriendTemplateGrants = Callable[[dict[str, Any]], tuple[str, ...] | None]


def friend_template_grants(
    record: dict[str, Any], namespace: Callable[[str], tuple[str, ...] | None]
) -> tuple[str, ...] | None:
    """Identify each friend by its semantic namespace, not its lexical record."""
    if record.get("kind") not in (
        "CXXRecordDecl",
        "ClassTemplateSpecializationDecl",
        "ClassTemplatePartialSpecializationDecl",
    ):
        return None
    targets = set()
    for child in ast_inner(record):
        if child.get("kind") != "FriendDecl":
            continue
        for declaration in ast_inner(child):
            if declaration.get("kind") != "ClassTemplateDecl":
                continue
            name = declaration.get("name")
            parent = declaration.get("parentDeclContextId")
            if not isinstance(name, str) or not name or not isinstance(parent, str):
                return None
            scope = namespace(parent)
            if scope is None:
                return None
            targets.add("::".join((*scope, name)))
    return tuple(sorted(targets))


def friend_template_grant_reader(
    translation_unit: str | None,
    namespace_scope: Callable[[str], tuple[tuple[str, ...], ScopePath] | None],
) -> FriendTemplateGrants:
    def namespace(parent: str) -> tuple[str, ...] | None:
        if parent == translation_unit:
            return ()
        scope = namespace_scope(parent)
        return scope[0] if scope is not None else None

    return partial(friend_template_grants, namespace=namespace)


def record_friend_template_grants(
    root: dict[str, Any], candidates: set[str]
) -> dict[str, tuple[str, ...]]:
    """Join ordinary namespace-scope definitions, including an observed empty set.

    Keep specializations, nested classes and anonymous namespaces out of the
    name join. A friend can belong to a different namespace from its owner.
    Index those semantic parents before reading any grants.
    """
    if not candidates:
        return {}
    namespaces: dict[str, tuple[str, ...]] = {}
    if isinstance(unit := root.get("id"), str):
        namespaces[unit] = ()
    records: dict[str, dict[str, Any]] = {}
    ambiguous: set[str] = set()

    # A list, not a recursive closure: a function that names itself is a cycle,
    # which would hold the tree until a collection.
    pending: list[tuple[dict[str, Any], tuple[str, ...], tuple[str, ...]]] = [
        (root, (), ())
    ]
    while pending:
        node, scope, xml_scope = pending.pop()
        nested_scopes = []
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                nested_scopes.append((child, scope, xml_scope))
            elif isinstance(name, str) and name:
                if kind == "NamespaceDecl":
                    nested = (*scope, name)
                    if isinstance(key := child.get("id"), str):
                        namespaces[key] = nested
                    nested_scopes.append(
                        (child, nested, castxml_scope(xml_scope, child))
                    )
                elif (
                    kind == "CXXRecordDecl"
                    and child.get("completeDefinition") is True
                    and child.get("tagUsed") in {"class", "struct"}
                    and name in candidates
                ):
                    owner = "::".join((*xml_scope, name))
                    if owner in records or child.get("isInvalid"):
                        ambiguous.add(owner)
                    records[owner] = child
        pending.extend(reversed(nested_scopes))

    return {
        owner: grants
        for owner, record in records.items()
        if owner not in ambiguous
        and (grants := friend_template_grants(record, namespaces.get)) is not None
    }
