# SPDX-License-Identifier: Apache-2.0
"""Linkage spellings shared by Clang declarations and vtable slots."""

from __future__ import annotations

from typing import Any

from ....model.name_decoration.macho_underscore import decode_itanium, encode
from .ast_inner import ast_inner


def has_explicit_asm_label(node: dict[str, Any]) -> bool:
    """Whether *node* (a clang ``FunctionDecl``/``VarDecl``) carries an
    explicit ``asm("...")`` label -- clang emits a distinct ``AsmLabelAttr``
    child under the declaration's own ``"inner"`` list (verified against a
    real Clang 18 install: ``void f() asm("__Zfake");`` compiled with
    ``--target=x86_64-apple-darwin`` reports both a literal, unmangled
    ``mangledName`` of ``"__Zfake"`` AND this attribute, distinguishing it
    structurally from an ordinary function's compiler-computed, genuinely
    decorated ``mangledName`` -- unlike ``DeprecatedAttr``
    (:func:`clang_deprecated_message`), which carries an optional message
    key, this attribute carries no useful payload; its mere presence is
    the whole signal.
    """
    return any(
        isinstance(child, dict) and child.get("kind") == "AsmLabelAttr"
        for child in ast_inner(node)
    )


def undecorated_symbol(node: dict[str, Any]) -> str:
    """*node*'s mangled name without the ``_`` a Mach-O target puts before it.

    An ``asm`` label is the programmer's own spelling and is kept."""
    symbol = str(node.get("mangledName") or "")
    if has_explicit_asm_label(node):
        return symbol
    name = str(node.get("name") or "")
    return name if name and symbol == encode(name) else decode_itanium(symbol)
