# SPDX-License-Identifier: Apache-2.0
"""Resolve pack-indexed scalar slots in returned function pointers."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from ....model.fundamental_type import is_fundamental_type_spelling
from .ast_inner import ast_inner
from .context import has_explicit_asm_label
from .return_type import return_type
from .typedefs import pack_index_alias_target

_SLOT = r"(?:::)?[A-Za-z_][\w: ]*"
_CALLBACK_RETURN = re.compile(rf"({_SLOT})\s+\(\*\)\(({_SLOT})\)( noexcept)?")
_NAMED_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "RecordDecl"}


def _scalar(spelling: str) -> bool:
    return not any(
        char in spelling for char in "*&()[]"
    ) and is_fundamental_type_spelling(spelling)


def resolve_callback_return(
    spelling: str, pack_aliases: Mapping[str, str]
) -> str | None:
    """Use the two observed slots and literal exception specification.

    Only a free function pointer with one scalar parameter is covered. The
    printer spelling must establish both slots, and at least one must name a
    concrete pack-index alias.
    """
    if not pack_aliases or not (match := _CALLBACK_RETURN.fullmatch(spelling)):
        return None
    result, argument = (slot.strip() for slot in match.group(1, 2))
    selected_result = pack_aliases.get(result.removeprefix("::"))
    selected_argument = pack_aliases.get(argument.removeprefix("::"))
    if selected_result is None and selected_argument is None:
        return None
    result = selected_result or result
    argument = selected_argument or argument
    if _scalar(result) and _scalar(argument):
        return f"{result} (*)({argument}){match[3] or ''}"
    return None


def _declarations(
    root: dict[str, Any],
) -> Iterator[tuple[dict[str, Any], tuple[str, ...], bool]]:
    """Walk named declaration scopes and linkage blocks, without function bodies."""
    pending: list[tuple[dict[str, Any], tuple[str, ...], bool]] = [(root, (), False)]
    while pending:
        node, scope, c_linkage = pending.pop()
        kind = node.get("kind")
        if kind in {"FunctionDecl", "TypeAliasDecl"}:
            yield node, scope, c_linkage
            continue
        if kind in _NAMED_SCOPES:
            name = node.get("name")
            if not isinstance(name, str) or not name or node.get("isImplicit"):
                continue
            scope = (*scope, name)
        elif kind == "LinkageSpecDecl":
            c_linkage = node.get("language") == "C"
        elif kind != "TranslationUnitDecl":
            continue
        pending.extend((child, scope, c_linkage) for child in ast_inner(node))


def clang_pack_callback_returns(root: dict[str, Any]) -> dict[str, str]:
    """Read unambiguous file-scope C returns for the CastXML sidecar."""
    aliases: dict[str, str] = {}
    functions: list[tuple[str, str]] = []
    for node, scope, c_linkage in _declarations(root):
        name = node.get("name")
        if not isinstance(name, str) or not name:
            continue
        if node.get("kind") == "TypeAliasDecl":
            if target := pack_index_alias_target(node):
                aliases["::".join((*scope, name))] = target
        elif c_linkage and not scope and not has_explicit_asm_label(node):
            qualtype = (node.get("type") or {}).get("qualType")
            functions.append(
                (name, return_type(qualtype) if isinstance(qualtype, str) else "")
            )

    observed: dict[str, str | None] = {}
    conflicts: set[str] = set()
    for name, spelling in functions:
        target = resolve_callback_return(spelling, aliases)
        if observed.setdefault(name, target) != target:
            conflicts.add(name)
    return {
        name: target
        for name, target in observed.items()
        if target is not None and name not in conflicts
    }
