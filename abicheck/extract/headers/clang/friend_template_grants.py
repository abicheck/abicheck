# SPDX-License-Identifier: Apache-2.0
"""Class-template friendship facts from direct Clang record children."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

from ....model.identity import ScopePath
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
