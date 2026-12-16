# SPDX-License-Identifier: Apache-2.0
"""Recover names that Clang omits from dependent reference nodes."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ....model.identity import canonicalize_type_param_references
from .ast_inner import ast_inner

_TOKEN = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|"""
    r"[A-Za-z_]\w*|[0-9][\w'.]*|::|->|&&|\|\||\+\+|--|<<|>>|[=!<>]=|\S",
    re.S,
)
_OBJECT_ALIAS = re.compile(r"[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+([A-Za-z_]\w*)[\r\n]")


def _macro_reference(
    begin: dict[str, Any],
    end: dict[str, Any],
    header: str,
    span: Callable[[str, int, int], str | None],
) -> str | None:
    """Read an object-like macro that replaces the leading name with one token."""
    spelling = begin.get("spellingLoc") or {}
    expansion = begin.get("expansionLoc") or {}
    if (
        not spelling
        or not expansion
        or expansion.get("isMacroArgExpansion")
        or "expansionLoc" in end
        or "spellingLoc" in end
        or any(point.get("file", header) != header for point in (expansion, end))
        or any(
            type(point.get(key)) is not int
            for point in (spelling, expansion, end)
            for key in ("offset", "tokLen")
        )
        or type(spelling.get("col")) is not int
    ):
        return None
    name_end = expansion["offset"] + expansion["tokLen"]
    macro = span(header, expansion["offset"], name_end)
    definition_end = spelling["offset"] + spelling["tokLen"]
    definition = span(
        spelling.get("file", header),
        spelling["offset"] - spelling["col"] + 1,
        definition_end + 1,
    )
    matched = _OBJECT_ALIAS.fullmatch(definition or "")
    if matched is None or matched[1] != macro:
        return None
    tail = span(header, name_end, end["offset"] + end["tokLen"])
    return matched[2] + tail if tail is not None else None


def written_expression(
    node: dict[str, Any], header: str, span: Callable[[str, int, int], str | None]
) -> str | None:
    extent = node.get("range") or {}
    begin, end = extent.get("begin") or {}, extent.get("end") or {}
    if (
        all(
            point.get("file", header) == header
            and type(point.get("offset")) is int
            and "expansionLoc" not in point
            and "spellingLoc" not in point
            for point in (begin, end)
        )
        and type(end.get("tokLen")) is int
    ):
        return span(header, begin["offset"], end["offset"] + end["tokLen"])
    return _macro_reference(begin, end, header, span)


def dependent_references(
    condition: dict[str, Any],
    names: tuple[str, ...],
    header: str,
    span: Callable[[str, int, int], str | None],
) -> list[list[str] | None]:
    refs: list[list[str] | None] = []
    nodes = [condition]
    while nodes:
        node = nodes.pop()
        if node.get("kind") == "DependentScopeDeclRefExpr":
            # Clang JSON leaves the qualified name and template arguments
            # out of this node. Its range can still identify the reference.
            written = written_expression(node, header, span)
            if written is None:
                refs.append(None)
            else:
                tokens = [
                    token.group()
                    for token in _TOKEN.finditer(written)
                    if token.lastgroup != "comment"
                ]
                refs.append(
                    [
                        token
                        if (i and tokens[i - 1] in {"::", "->", "."})
                        or tokens[max(0, i - 2) : i] == ["::", "template"]
                        else canonicalize_type_param_references(token, names)
                        for i, token in enumerate(tokens)
                    ]
                )
        nodes.extend(
            child for child in reversed(ast_inner(node)) if isinstance(child, dict)
        )
    return refs
