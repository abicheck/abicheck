# SPDX-License-Identifier: Apache-2.0
"""Resolve concrete pack-index aliases used in supported function signatures."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ....model.fundamental_type import is_fundamental_type_spelling
from ..pack_index_returns import PackIndexReturn, wrap_pack_index_return
from .ast_inner import ast_inner
from .context import _Decl, qualified_name
from .pack_index_callback_returns import resolve_callback_return
from .typedefs import decorated_pack_return_alias, pack_index_alias_target

_QUALIFIED = r"((?:::)?(?:[A-Za-z_]\w*::)+[A-Za-z_]\w*)"
_POINTER = re.compile(rf"{_QUALIFIED}\s*\*")
_ARRAY_REF = re.compile(rf"{_QUALIFIED}\s*\(&\)\[(\d+)\]")
_CALLBACK = re.compile(rf"void \(\*\)\({_QUALIFIED}\)")
_RETURN_NAME = r"((?:::)?(?:[A-Za-z_]\w*::)*[A-Za-z_]\w*)"
_RETURN = re.compile(
    rf"((?:(?:const|volatile)\s+)*){_RETURN_NAME}((?:\s+(?:const|volatile))*)\s*(&&|[&*])?"
)
_RETURN_DECLS = {"FunctionDecl", "CXXMethodDecl", "TypeAliasDecl", "TypedefDecl"}
_ORDERED_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "RecordDecl"}
_LookupScope = tuple[str, ...] | int


class _ReturnVisibility:
    """Declaration positions and named bindings in namespaces and records."""

    def __init__(self, root: dict[str, Any]) -> None:
        self.positions: dict[int, int] = {}
        self.namespace_functions: set[int] = set()
        self.method_owners: dict[int, int] = {}
        self.bindings: dict[tuple[_LookupScope, str], tuple[int, str | None]] = {}
        self.opaque: dict[tuple[str, ...], int] = {}
        pending: list[tuple[Any, _LookupScope]] = [(root, ())]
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
            if kind in _RETURN_DECLS:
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

    def _record_binding(
        self, node: dict[str, Any], scope: _LookupScope, position: int
    ) -> None:
        kind = node.get("kind")
        name = node.get("name")
        if isinstance(scope, tuple):
            if kind == "FunctionDecl":
                self.namespace_functions.add(id(node))
            if kind in {"ExportDecl", "ImportDecl", "UsingDirectiveDecl"} or (
                kind == "NamespaceDecl" and (not name or node.get("isInline"))
            ):
                # These can introduce unqualified bindings without a sibling
                # declaration of that name at the point of lookup.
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
            self.bindings.setdefault((scope, name), (position, None))


class PackIndexAliases:
    """Clang supplies a declaration ID for direct uses, and a written name
    for uses under an outer declarator.
    """

    def __init__(self, aliases: Sequence[_Decl], root: dict[str, Any]) -> None:
        self.by_id: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        self.direct_returns: dict[str, str | PackIndexReturn] = {}
        self._return_decls: dict[str, _Decl] = {}
        self._returns_by_id: dict[str, str | PackIndexReturn] = {}
        self._return_names: set[str] = set()
        self._root = root
        self._visibility: _ReturnVisibility | None = None
        for alias in aliases:
            target = pack_index_alias_target(alias.node)
            resolved = (
                target
                if target is not None
                else decorated_pack_return_alias(alias.node)
            )
            if resolved is None:
                continue
            name = qualified_name(alias)
            self.direct_returns[name] = resolved
            self._return_decls[name] = alias
            self._return_names.add(name.rsplit("::", 1)[-1])
            node_id = alias.node.get("id")
            if isinstance(node_id, str):
                self._returns_by_id[node_id] = resolved
            if target is None or alias.node.get("kind") != "TypeAliasDecl":
                continue
            if not is_fundamental_type_spelling(target):
                continue
            if isinstance(node_id, str):
                self.by_id[node_id] = target
            self.by_name[name] = target

    def resolve_return(
        self, spelling: str, entry: _Decl, *, is_extern_c: bool
    ) -> str | None:
        """Resolve C returns and anchored or visible local C++ return aliases."""
        if not self.direct_returns:
            return None
        if is_extern_c:
            if entry.scope:
                return None
        elif entry.node.get("kind") not in {
            "FunctionDecl",
            "CXXMethodDecl",
        } or not entry.node.get("mangledName"):
            return None
        if match := _RETURN.fullmatch(spelling):
            before, name, after, operator = match.groups()
            if is_extern_c or name.startswith("::"):
                if is_extern_c and not re.fullmatch(_QUALIFIED, name):
                    return None
                target = self.direct_returns.get(name.removeprefix("::"))
            else:
                target = self._visible_return(name, entry)
            qualifiers = tuple(before.split() + after.split())
            return wrap_pack_index_return(target, operator or "", qualifiers)
        return resolve_callback_return(spelling, self.by_name) if is_extern_c else None

    def _visible_return(self, name: str, entry: _Decl) -> str | PackIndexReturn | None:
        if name.rsplit("::", 1)[-1] not in self._return_names or entry.node.get(
            "parentDeclContextId"
        ):
            return None
        if self._visibility is None:
            self._visibility = _ReturnVisibility(self._root)
        visibility = self._visibility
        function_node = id(entry.node)
        function_at = visibility.positions.get(function_node)
        if function_at is None:
            return None
        local = self._earlier_return(
            name, entry, len(entry.scope), visibility, function_at
        )
        if local is not None:
            return local

        head, separator, _ = name.partition("::")
        in_namespace = function_node in visibility.namespace_functions
        if not separator:
            # The explicit using-declaration supplies the target ID. Match
            # its lexical scope and point of declaration, including for a
            # class that exposes one of several same-named base aliases.
            using_scope: _LookupScope | None
            if in_namespace:
                if visibility.opaque.get(entry.scope, function_at) < function_at:
                    return None
                using_scope = entry.scope
            else:
                using_scope = visibility.method_owners.get(function_node)
            if using_scope is not None:
                binding = visibility.bindings.get((using_scope, name))
                if binding is not None and binding[0] < function_at and binding[1]:
                    return self._returns_by_id.get(binding[1])
            return None
        if not in_namespace:
            return None

        # A qualified name searches outward for its first component alone.
        # Once it finds a binding, an outer lookalike cannot supply the tail.
        for depth in range(len(entry.scope), -1, -1):
            scope = entry.scope[:depth]
            if visibility.opaque.get(scope, function_at) < function_at:
                return None
            binding = visibility.bindings.get((scope, head))
            if binding is None or binding[0] >= function_at:
                continue
            return self._earlier_return(name, entry, depth, visibility, function_at)
        return None

    def _earlier_return(
        self,
        name: str,
        entry: _Decl,
        depth: int,
        visibility: _ReturnVisibility,
        function_at: int,
    ) -> str | PackIndexReturn | None:
        key = "::".join((*entry.scope[:depth], name))
        alias = self._return_decls.get(key)
        scope_path = entry.scope_path[:depth]
        if alias is None or alias.scope_path[:depth] != scope_path:
            return None
        if visibility.positions.get(id(alias.node), function_at) < function_at:
            return self.direct_returns[key]
        return None

    def resolve(self, param: Mapping[str, Any], *, global_scope: bool) -> str | None:
        if not self.by_id:
            return None
        info = param.get("type")
        if not isinstance(info, dict):
            return None
        if isinstance(node_id := info.get("typeAliasDeclId"), str):
            target = self.by_id.get(node_id)
            # The compiler accounts for qualifiers and parameter adjustments.
            if target == info.get("desugaredQualType"):
                return target
            return None
        spelling = info.get("qualType")
        if not global_scope or not isinstance(spelling, str):
            return None
        # Clang's JSON gives no nested alias IDs. At file scope the qualified
        # name in these exact declarator positions identifies the alias.
        for pattern, fmt in (
            (_POINTER, "{} *"),
            (_ARRAY_REF, "{} (&)[{}]"),
            (_CALLBACK, "void (*)({})"),
        ):
            if match := pattern.fullmatch(spelling):
                target = self.by_name.get(match[1].removeprefix("::"))
                if target is not None:
                    return fmt.format(target, *match.groups()[1:])
        return None
