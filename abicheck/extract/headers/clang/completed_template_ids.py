# SPDX-License-Identifier: Apache-2.0
"""What a template-id written without its non-type defaults names.

``Small<int>`` with ``template <class T, int N = 4> struct Small`` *is*
``Small<int, 4>``, the name its record carries. Naming it declares that
specialization, so the AST always holds the one a written form means.
"""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .templates import (
    _specialization_spelling,
    _template_param_defaults,
    _template_param_kinds,
)

__all__ = ["completed_template_ids"]

_PARAMETERS = (
    "TemplateTypeParmDecl",
    "NonTypeTemplateParmDecl",
    "TemplateTemplateParmDecl",
)
_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "ClassTemplateSpecializationDecl"}


def _defaulted_value_from(template: dict[str, Any]) -> int | None:
    """The first defaulted position, when a default there or after it is a
    value; type defaults alone already have a spelling of their own."""
    parameters = [
        child
        for child in ast_inner(template)
        if isinstance(child, dict) and child.get("kind") in _PARAMETERS
    ]
    for position, parameter in enumerate(parameters):
        if parameter.get("defaultArg"):
            tail = parameters[position:]
            values = any(p.get("kind") == "NonTypeTemplateParmDecl" for p in tail)
            return position if values else None
    return None


def _literal(node: Any) -> str | None:
    """The value of a literal default, through the casts around it."""
    while isinstance(node, dict):
        value = node.get("value")
        kind = str(node.get("kind"))
        if kind == "CXXBoolLiteralExpr" and isinstance(value, bool):
            return "true" if value else "false"
        if kind in {"IntegerLiteral", "ConstantExpr"} and value is not None:
            return str(value)
        inner = ast_inner(node)
        node = inner[0] if len(inner) == 1 else None
    return None


def _defaults(template: dict[str, Any]) -> list[str | None]:
    values = [
        _literal(child) if child.get("defaultArg") else None
        for child in ast_inner(template)
        if isinstance(child, dict) and child.get("kind") in _PARAMETERS
    ]
    types = _template_param_defaults(template)
    return [t or v for t, v in zip(types, values, strict=False)]


def completed_template_ids(root: dict[str, Any]) -> dict[str, str]:
    """``ns::Small<int>`` -> ``ns::Small<int, 4>``, unambiguous names only."""
    found: dict[str, set[tuple[str, bool]]] = {}

    def specializations(template: dict[str, Any], scope: tuple[str, ...]) -> None:
        first = _defaulted_value_from(template)
        if first is None:
            return
        name = str(template.get("name") or "")
        kinds, defaults = _template_param_kinds(template), _defaults(template)
        for node in ast_inner(template):
            if (
                not isinstance(node, dict)
                or node.get("kind") != "ClassTemplateSpecializationDecl"
            ):
                continue
            full = _specialization_spelling(node, name, kinds)
            if full is None:
                continue
            arguments = _arguments(node, name, kinds)
            for count in range(first, len(arguments)):
                rest = arguments[count:]
                spelled = rest == defaults[count:]
                short = f"{name}<{', '.join(arguments[:count])}>"
                key = "::".join((*scope, short))
                found.setdefault(key, set()).add(("::".join((*scope, full)), spelled))

    def walk(node: dict[str, Any], scope: tuple[str, ...]) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind = child.get("kind")
            if kind == "LinkageSpecDecl":
                walk(child, scope)
            elif kind == "ClassTemplateDecl":
                specializations(child, scope)
            elif kind in _SCOPES and child.get("name"):
                walk(child, (*scope, str(child["name"])))

    walk(root, ())
    completed = {}
    for key, candidates in found.items():
        by_default = [full for full, spelled in candidates if spelled]
        if len(by_default) == 1:
            completed[key] = by_default[0]
        elif len(candidates) == 1:
            completed[key] = next(iter(candidates))[0]
    return completed


def _arguments(node: dict[str, Any], name: str, kinds: Any) -> list[str]:
    """The arguments of *node*, each spelled as in its full name."""
    children = [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "TemplateArgument"
    ]
    out = []
    for position, child in enumerate(children):
        one = _specialization_spelling(
            {"inner": [child]}, "", [kinds[position]] if kinds else None
        )
        if one is None or child.get("isPack"):
            return []
        out.append(one[1:-1])
    return out
