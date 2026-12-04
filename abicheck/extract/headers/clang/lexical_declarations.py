# SPDX-License-Identifier: Apache-2.0
"""Point-of-declaration evidence from ordinary Clang lexical scopes."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner

_DECLARATIONS = {"FunctionDecl", "CXXMethodDecl", "TypeAliasDecl", "TypedefDecl"}
_ORDERED_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "RecordDecl"}
_NAMED_TARGETS = _ORDERED_SCOPES | {"EnumDecl", "TypeAliasDecl", "TypedefDecl"}
LexicalScope = tuple[str, ...] | int


class LexicalDeclarationIndex:
    """Declaration positions and named bindings in namespaces and records."""

    def __init__(self, root: dict[str, Any]) -> None:
        self.positions: dict[int, int] = {}
        self.namespace_functions: set[int] = set()
        self.method_owners: dict[int, int] = {}
        self.bindings: dict[tuple[LexicalScope, str], tuple[int, str | None]] = {}
        self.opaque: dict[tuple[str, ...], int] = {}
        self._implicit_bindings: dict[tuple[str, ...], int] = {}
        self._directives: dict[
            tuple[str, ...], list[tuple[int, tuple[str, ...] | None]]
        ] = {}
        self._paths_by_id: dict[str, tuple[str, ...]] = {}
        pending: list[tuple[Any, LexicalScope]] = [(root, ())]
        position = 0
        while pending:
            node, scope = pending.pop()
            if not isinstance(node, dict):
                continue
            kind = node.get("kind")
            if node.get("isImplicit") and kind != "UsingShadowDecl":
                continue
            position += 1
            name = node.get("name")
            if kind in _DECLARATIONS:
                self.positions[id(node)] = position
            self._record_binding(node, scope, position)
            if kind in {"TranslationUnitDecl", "LinkageSpecDecl"}:
                child_scope = scope
            elif (
                kind in _ORDERED_SCOPES
                and name
                and not node.get("isInline")
                and not node.get("parentDeclContextId")
            ):
                child_scope = (
                    (*scope, name)
                    if isinstance(scope, tuple) and kind == "NamespaceDecl"
                    else id(node)
                )
            else:
                continue
            pending.extend((child, child_scope) for child in reversed(ast_inner(node)))

    def file_scope_alias_visible(
        self, scope: tuple[str, ...], alias: dict[str, Any], function: dict[str, Any]
    ) -> bool:
        """An earlier alias in an ordinary namespace visible at file scope."""
        function_at = self.positions.get(id(function))
        if id(function) not in self.namespace_functions or function_at is None:
            return False
        if self.positions.get(id(alias), function_at) >= function_at:
            return False
        return all(
            self.opaque.get(scope[:depth], function_at) >= function_at
            for depth in range(len(scope) + 1)
        )

    def visible_name_path(
        self, spelling: str, scope: tuple[str, ...], function: dict[str, Any]
    ) -> tuple[str, ...] | None:
        """Resolve a name through ordinary namespaces at the declaration point."""
        function_at = self.positions.get(id(function))
        if id(function) not in self.namespace_functions or function_at is None:
            return None
        name = tuple(spelling.removeprefix("::").split("::"))
        # A relative qualified name looks up only its first component outward.
        # A closer binding blocks a fallback, even if we cannot resolve its tail.
        for depth in range(0 if spelling.startswith("::") else len(scope), -1, -1):
            base = scope[:depth]
            if self.opaque.get(base, function_at) < function_at:
                return (
                    None
                    if spelling.startswith("::")
                    else self._resolve_directive(name, scope, function_at)
                )
            binding = self.bindings.get((base, name[0]))
            if binding is not None and binding[0] < function_at:
                return self._resolve_path((*base, *name), function_at)
        return None

    def _resolve_directive(
        self, name: tuple[str, ...], scope: tuple[str, ...], function_at: int
    ) -> tuple[str, ...] | None:
        """Join a single nomination when no ordinary binding can compete."""
        targets: list[tuple[str, ...] | None] = []
        for depth in range(len(scope) + 1):
            base = scope[:depth]
            if self._implicit_bindings.get(base, function_at) < function_at:
                return None
            binding = self.bindings.get((base, name[0]))
            if binding is not None and binding[0] < function_at:
                # Directives can contribute at a common enclosing namespace.
                # Leave that ranking unresolved when there is a lexical rival.
                return None
            targets.extend(
                target
                for position, target in self._directives.get(base, ())
                if position < function_at
            )
        if len(targets) != 1 or (target := targets[0]) is None:
            return None
        # The nomination already names the namespace by ID. Only look up
        # members from there, stopping at another directive or implicit scope.
        return self._resolve_path(name, function_at, target)

    def _resolve_path(
        self, name: tuple[str, ...], function_at: int, scope: tuple[str, ...] = ()
    ) -> tuple[str, ...] | None:
        for part in name:
            if self.opaque.get(scope, function_at) < function_at:
                return None
            binding = self.bindings.get((scope, part))
            if binding is None or binding[0] >= function_at:
                return None
            _, target_id = binding
            if target_id is None:
                scope = (*scope, part)
            elif (target := self._paths_by_id.get(target_id)) is not None:
                scope = target
            else:
                return None
        return scope

    def _record_binding(
        self, node: dict[str, Any], scope: LexicalScope, position: int
    ) -> None:
        kind = node.get("kind")
        name = node.get("name")
        if isinstance(scope, tuple):
            if kind == "FunctionDecl":
                self.namespace_functions.add(id(node))
            if kind == "UsingDirectiveDecl":
                target_id = node.get("nominatedNamespace", {}).get("id")
                target = (
                    self._paths_by_id.get(target_id)
                    if isinstance(target_id, str)
                    else None
                )
                self._directives.setdefault(scope, []).append((position, target))
                self.opaque.setdefault(scope, position)
            elif kind in {"ExportDecl", "ImportDecl"} or (
                kind == "NamespaceDecl" and (not name or node.get("isInline"))
            ):
                # These can introduce unqualified bindings without a sibling
                # declaration of that name at the point of lookup.
                self._implicit_bindings.setdefault(scope, position)
                self.opaque.setdefault(scope, position)
        elif kind == "CXXMethodDecl":
            self.method_owners[id(node)] = scope
        if kind == "UsingShadowDecl":
            target = node.get("target", {})
            if isinstance(target, dict) and isinstance(
                target_name := target.get("name"), str
            ):
                target_id = target.get("id")
                self.bindings.setdefault(
                    (scope, target_name),
                    (position, target_id if isinstance(target_id, str) else None),
                )
        elif isinstance(scope, tuple) and kind != "UsingDecl" and isinstance(name, str):
            decl_id = node.get("id")
            path = (*scope, name)
            if isinstance(decl_id, str):
                if kind in _NAMED_TARGETS and not (
                    node.get("isInline") or node.get("parentDeclContextId")
                ):
                    self._paths_by_id[decl_id] = path
                elif kind == "NamespaceAliasDecl":
                    target = node.get("aliasedNamespace", {}).get("id")
                    if isinstance(target, str) and target in self._paths_by_id:
                        # Chains point to the earlier alias by its AST ID.
                        self._paths_by_id[decl_id] = self._paths_by_id[target]
            target_id = decl_id if kind == "NamespaceAliasDecl" else None
            self.bindings.setdefault((scope, name), (position, target_id))
