# SPDX-License-Identifier: Apache-2.0
"""The key that joins a copy or move constructor between CastXML and Clang.

CastXML names no symbol for a constructor, so its class and arity stand for it.
A copy and a move constructor share both, and their exception specifications
usually differ.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..clang.ast_inner import ast_inner


def transfer_constructor_key(class_name: str, params: Sequence[str]) -> str:
    """The join key of a copy or move constructor, ``ctor:<class>#copy`` or
    ``#move`` (``""`` for any other). The two share an arity, and a class with
    ``M(const M &)`` beside ``M(M &&) noexcept`` reads differently for each."""
    if not class_name or not params:
        return ""
    spelled = params[0].replace("const ", " ").replace("volatile ", " ").strip()
    named = spelled.rstrip("& ").partition("<")[0].rsplit("::", 1)[-1].strip()
    if not spelled.endswith("&") or (
        named != class_name.partition("<")[0].rsplit("::", 1)[-1]
    ):
        return ""
    return f"ctor:{class_name}#{'move' if spelled.endswith('&&') else 'copy'}"


def clang_transfer_key(node: dict[str, Any], scope: tuple[str, ...]) -> str:
    if node.get("kind") != "CXXConstructorDecl":
        return ""
    params = [
        c
        for c in ast_inner(node)
        if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
    ]
    if any(not c.get("init") for c in params[1:]):
        return ""
    types = [str((c.get("type") or {}).get("qualType") or "") for c in params]
    return transfer_constructor_key("::".join(scope), types)
