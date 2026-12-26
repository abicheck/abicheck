# SPDX-License-Identifier: Apache-2.0
"""The type a template's text names, whichever alias spells it.

Clang prints ``T = I`` with its desugared type beside it, but stops at the
first pointer, array or function: ``T = I *`` has no second text. The type tree
under a template argument still names each alias and its target, so the text is
rewritten from there. A member's own type has no such tree; what is left in it
is resolved against the snapshot's typedefs (``compare/pattern_types``).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from .ast_inner import ast_inner

__all__ = ["resolved_text", "unnamed_member_text"]

_UNNAMED = re.compile(r"\((?:unnamed|anonymous)(?: \w+)? at [^()]*\)")
#: A target that can replace its alias's name wherever that name stands.
_PLAIN = re.compile(r"[\w:<>, ]+")


def _aliases(node: dict[str, Any], written: str = "") -> Iterator[tuple[str, str]]:
    """``(name as written, target)`` of each alias in a type tree.

    The alias itself is printed with its scope; the ``ElaboratedType`` around
    it has the name as the header writes it."""
    children = [child for child in ast_inner(node) if isinstance(child, dict)]
    text = str((node.get("type") or {}).get("qualType") or "")
    if node.get("kind") == "TypedefType" and len(children) == 1:
        inner = children[0].get("type") or {}
        target = str(inner.get("desugaredQualType") or inner.get("qualType") or "")
        yield text, target
        yield written, target
    for child in children:
        yield from _aliases(child, text if node.get("kind") == "ElaboratedType" else "")


def resolved_text(declared: dict[str, Any], tree: dict[str, Any] | None = None) -> str:
    """The type a ``type`` object names, its aliases resolved.

    A dependent member (``typename X<U>::type``) has no such type yet: clang
    prints its scope incompletely, so the written form is kept.
    """
    written = str(declared.get("qualType") or "")
    text = str(declared.get("desugaredQualType") or written)
    if "typename " in text:
        return written
    if text != written or tree is None:
        return text
    for _ in range(8):  # an alias of an alias
        before = text
        for name, target in _aliases(tree):
            if name and target != name and _PLAIN.fullmatch(target):
                text = re.sub(rf"(?<![\w:]){re.escape(name)}(?![\w:])", target, text)
        if text == before:
            break
    return text


def unnamed_member_text(text: str, shape: str) -> str:
    """*text* with an unnamed class or enum, which clang prints by its place in
    the file, spelled by its members."""
    return _UNNAMED.sub(lambda _: shape, text)
