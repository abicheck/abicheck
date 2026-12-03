# SPDX-License-Identifier: Apache-2.0
"""Resolve concrete pack-index aliases used in C-linkage signatures."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from ....model.fundamental_type import is_fundamental_type_spelling
from .context import _Decl, qualified_name
from .pack_index_callback_returns import resolve_callback_return
from .typedefs import pack_index_alias_target

_QUALIFIED = r"((?:::)?(?:[A-Za-z_]\w*::)+[A-Za-z_]\w*)"
_POINTER = re.compile(rf"{_QUALIFIED}\s*\*")
_ARRAY_REF = re.compile(rf"{_QUALIFIED}\s*\(&\)\[(\d+)\]")
_CALLBACK = re.compile(rf"void \(\*\)\({_QUALIFIED}\)")
_RETURN = re.compile(rf"{_QUALIFIED}\s*(&&|[&*])?")


class PackIndexAliases:
    """Clang supplies a declaration ID for direct uses, and a written name
    for uses under an outer declarator.
    """

    def __init__(self, aliases: Sequence[_Decl]) -> None:
        self.by_id: dict[str, str] = {}
        self.by_name: dict[str, str] = {}
        for alias in aliases:
            target = pack_index_alias_target(alias.node)
            if target is None or not is_fundamental_type_spelling(target):
                continue
            if isinstance(node_id := alias.node.get("id"), str):
                self.by_id[node_id] = target
            self.by_name[qualified_name(alias)] = target

    def resolve_return(self, spelling: str) -> str | None:
        """Resolve a qualified scalar alias in a supported return declarator."""
        if self.by_name and (match := _RETURN.fullmatch(spelling)):
            target = self.by_name.get(match[1].removeprefix("::"))
            if target and not any(char in target for char in "*&()[]"):
                return f"{target} {match[2]}" if match[2] else target
        return resolve_callback_return(spelling, self.by_name)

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
