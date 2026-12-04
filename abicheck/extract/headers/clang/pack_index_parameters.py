# SPDX-License-Identifier: Apache-2.0
"""Resolve concrete pack-index aliases used in supported function signatures."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ....model.fundamental_type import is_fundamental_type_spelling
from ..pack_index_returns import PackIndexReturn, wrap_pack_index_return
from .context import _Decl, qualified_name
from .pack_index_callback_returns import resolve_callback_return
from .typedefs import decorated_pack_return_alias, pack_index_alias_target

_QUALIFIED = r"((?:::)?(?:[A-Za-z_]\w*::)+[A-Za-z_]\w*)"
_POINTER = re.compile(rf"{_QUALIFIED}\s*\*")
_ARRAY_REF = re.compile(rf"{_QUALIFIED}\s*\(&\)\[(\d+)\]")
_CALLBACK = re.compile(rf"void \(\*\)\({_QUALIFIED}\)")
_RETURN = re.compile(
    rf"((?:(?:const|volatile)\s+)*){_QUALIFIED}((?:\s+(?:const|volatile))*)\s*(&&|[&*])?"
)


class PackIndexAliases:
    """Clang supplies a declaration ID for direct uses, and a written name
    for uses under an outer declarator.
    """

    def __init__(self, aliases: Sequence[_Decl]) -> None:
        self.by_id: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        self.direct_returns: dict[str, str | PackIndexReturn] = {}
        for alias in aliases:
            target = pack_index_alias_target(alias.node)
            if target is None:
                if decorated := decorated_pack_return_alias(alias.node):
                    self.direct_returns[qualified_name(alias)] = decorated
                continue
            name = qualified_name(alias)
            self.direct_returns[name] = target
            if alias.node.get("kind") != "TypeAliasDecl":
                continue
            if not is_fundamental_type_spelling(target):
                continue
            if isinstance(node_id := alias.node.get("id"), str):
                self.by_id[node_id] = target
            self.by_name[name] = target

    def resolve_return(
        self, spelling: str, entry: _Decl, *, is_extern_c: bool
    ) -> str | None:
        """Resolve file-scope C returns and anchored aliases of C++ functions and methods."""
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
            # A relative name in a C++ signature can bind inside an enclosing
            # namespace, record or using directive. The function AST has
            # no return TypeAliasDecl ID to disambiguate that lookup.
            if not is_extern_c and not name.startswith("::"):
                return None
            target = self.direct_returns.get(name.removeprefix("::"))
            qualifiers = tuple(before.split() + after.split())
            return wrap_pack_index_return(target, operator or "", qualifiers)
        return resolve_callback_return(spelling, self.by_name) if is_extern_c else None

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
