# SPDX-License-Identifier: Apache-2.0
"""Resolve concrete pack-index aliases used in supported function signatures."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ....model.fundamental_type import is_fundamental_type_spelling
from ..pack_index_returns import PackIndexReturn, wrap_pack_index_return
from .context import _Decl, qualified_name
from .lexical_declarations import LexicalDeclarationIndex, LexicalScope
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
        self._method_returns: dict[str, str] = {}
        self._return_names: set[str] = set()
        self._root = root
        self._visibility: LexicalDeclarationIndex | None = None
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
        resolved = self._resolve_declared_return(
            spelling, entry, is_extern_c=is_extern_c
        )
        node = entry.node
        if node.get("kind") != "CXXMethodDecl":
            return resolved
        # An out-of-line definition uses its class's semantic scope. If the
        # written name did not resolve lexically, the compiler's previousDecl
        # identifies the earlier declaration of the same function type.
        previous = node.get("previousDecl")
        if (
            resolved is None
            and node.get("parentDeclContextId")
            and isinstance(previous, str)
        ):
            resolved = self._method_returns.get(previous)
        if resolved is not None and isinstance(node_id := node.get("id"), str):
            self._method_returns[node_id] = resolved
        return resolved

    def _resolve_declared_return(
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
            self._visibility = LexicalDeclarationIndex(self._root)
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
            using_scope: LexicalScope | None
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
        visibility: LexicalDeclarationIndex,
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
