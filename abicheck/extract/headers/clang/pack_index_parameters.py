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


def _declaration_order(root: dict[str, Any]) -> dict[int, int]:
    """Preorder of ordinary declarations in the TU's lexical declaration lists."""
    positions: dict[int, int] = {}
    pending = [root]
    while pending:
        node = pending.pop()
        if not isinstance(node, dict) or node.get("isImplicit"):
            continue
        kind = node.get("kind")
        if kind in _RETURN_DECLS:
            positions[id(node)] = len(positions)
        elif kind in {"TranslationUnitDecl", "LinkageSpecDecl"} or (
            kind in _ORDERED_SCOPES
            and node.get("name")
            and not node.get("isInline")
            and not node.get("parentDeclContextId")
        ):
            pending.extend(reversed(ast_inner(node)))
    return positions


class PackIndexAliases:
    """Clang supplies a declaration ID for direct uses, and a written name
    for uses under an outer declarator.
    """

    def __init__(self, aliases: Sequence[_Decl], root: dict[str, Any]) -> None:
        self.by_id: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        self.direct_returns: dict[str, str | PackIndexReturn] = {}
        self._return_decls: dict[str, _Decl] = {}
        self._root = root
        self._positions: dict[int, int] | None = None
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
            if target is None or alias.node.get("kind") != "TypeAliasDecl":
                continue
            if not is_fundamental_type_spelling(target):
                continue
            if isinstance(node_id := alias.node.get("id"), str):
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
                target = self._visible_local_return(name, entry)
            qualifiers = tuple(before.split() + after.split())
            return wrap_pack_index_return(target, operator or "", qualifiers)
        return resolve_callback_return(spelling, self.by_name) if is_extern_c else None

    def _visible_local_return(
        self, name: str, entry: _Decl
    ) -> str | PackIndexReturn | None:
        # The function AST gives no binding for a written return name. A
        # direct declaration in its own lexical scope wins before any lookup
        # in an enclosing scope. Do not search outward or follow imports.
        key = "::".join((*entry.scope, name))
        alias = self._return_decls.get(key)
        if alias is None or entry.node.get("parentDeclContextId"):
            return None
        if alias.scope_path[: len(entry.scope_path)] != entry.scope_path:
            return None
        if self._positions is None:
            self._positions = _declaration_order(self._root)
        alias_at = self._positions.get(id(alias.node))
        function_at = self._positions.get(id(entry.node))
        if alias_at is not None and function_at is not None and alias_at < function_at:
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
