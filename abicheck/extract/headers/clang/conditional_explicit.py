# SPDX-License-Identifier: Apache-2.0
"""Written C++20 `explicit` conditions absent from Clang's JSON AST.

An AST declaration pins the subject, access, file and exact specifier range.
It never decides whether the expression evaluates to true for a particular
specialization. A template's unconditional functions are read too, because
one version can write a condition where the other has none.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ....model import castxml_source_contract as keys
from ....model.identity import canonicalize_type_param_references
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .explicit_specifier import _balanced, _tokens, classify_specifier_tokens
from .source_spans import source_span_reader

_TEMPLATE_PARAMETERS = {
    "TemplateTypeParmDecl",
    "NonTypeTemplateParmDecl",
    "TemplateTemplateParmDecl",
}


_SUBJECTS = {"CXXConstructorDecl", "CXXConversionDecl"}
#: ``T () const``, the type of ``operator T() const``.
_CONVERSION_TYPE = re.compile(r"([^()]*[^() ]) ?(\(\).*)")


def _declarator(node: dict[str, Any], record: str) -> str | None:
    """``Box(T, int)`` or ``operator T() const``, or None when not read."""
    if node.get("kind") == "CXXConversionDecl":
        spelling = (node.get("type") or {}).get("qualType", "")
        written = _CONVERSION_TYPE.fullmatch(spelling)
        return f"operator {written[1]}{written[2]}" if written else None
    args = [
        (arg.get("type") or {}).get("qualType", "")
        for arg in ast_inner(node)
        if arg.get("kind") == "ParmVarDecl"
    ]
    if not all(isinstance(t, str) and t for t in args):
        return None
    if node.get("variadic"):
        args.append("...")
    return f"{record}({', '.join(args)})"


def _condition(
    ctor: dict[str, Any],
    name: str,
    file: str,
    span: Callable[[str, int, int], str | None],
    *,
    unconditional: bool,
) -> str | None:
    begin = (ctor.get("range") or {}).get("begin") or {}
    loc = ctor.get("loc") or {}
    if not file or any(
        "expansionLoc" in point
        or "spellingLoc" in point
        or point.get("file", file) != file
        for point in (begin, loc)
    ):
        return None
    start, stop = begin.get("offset"), loc.get("offset")
    if not isinstance(start, int) or not isinstance(stop, int) or start > stop:
        return None
    if span(file, stop, stop + len(name.encode())) != name:
        return None
    # Nothing is written before the name of a plain `Box(T);`.
    text = span(file, start, stop) if start < stop else ""
    # The narrow specifier lexer does not handle literals, continuations
    # or preprocessor directives. Never compare unselected branches.
    if text is None or any(c in text for c in ('"', "'", "#", "\\", "\ufffd")):
        return None
    tokens = _tokens(text)
    decided = classify_specifier_tokens(tokens)
    if unconditional and isinstance(decided, bool):
        return "explicit" if decided else "implicit"
    if tokens.count("explicit") != 1 or decided != "dependent":
        return None
    i = tokens.index("explicit") + 1
    end = _balanced(tokens, i, "(", ")")
    if end is None or classify_specifier_tokens(tokens[end:]) is not False:
        return None
    # Keep adjacent identifiers distinct (e.g. unsigned long vs unsignedlong).
    expr: list[str] = []
    for token in tokens[i + 1 : end - 1]:
        if expr and expr[-1].isidentifier() and token.isidentifier():
            expr.append(" ")
        expr.append(token)
    return f"explicit({''.join(expr)})"


def _template_parameters(template: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        str(p.get("name") or "")
        for p in ast_inner(template)
        if p.get("kind") in _TEMPLATE_PARAMETERS
    )


def _written_arguments(node: dict[str, Any]) -> str | None:
    """``<T *>`` of a partial specialization over types; None for any other."""
    arguments = [
        str((a.get("type") or {}).get("qualType") or "")
        for a in ast_inner(node)
        if a.get("kind") == "TemplateArgument"
    ]
    return f"<{', '.join(arguments)}>" if arguments and all(arguments) else None


def conditional_explicit_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Read named records, class templates and partial specializations included.

    Never mix a pattern with its implicit specializations, or pair constrained
    overloads sharing a parameter list by declaration order.
    """
    span = source_span_reader()
    seen: dict[str, tuple[str, str] | None] = {}

    def record(
        node: dict[str, Any],
        scope: tuple[str, ...],
        class_params: tuple[str, ...],
        file: str,
        arguments: str = "",
    ) -> None:
        name = node.get("name")
        if (
            not isinstance(name, str)
            or not name
            or not node.get("completeDefinition")
            or node.get("isInvalid")
        ):
            return
        inside = (*scope, name + arguments)
        public = node.get("tagUsed") in ("struct", "union")
        for child in ast_inner(node):
            file = _loc_file(child, file)
            if child.get("kind") == "AccessSpecDecl":
                public = child.get("access") == "public"
            if public and not child.get("isImplicit"):
                enter(child, inside, class_params, file)
            params = class_params
            if child.get("kind") == "FunctionTemplateDecl":
                params = (*params, *_template_parameters(child))
                # The pattern comes first; its instantiations follow it.
                child = next(
                    (d for d in ast_inner(child) if d.get("kind") in _SUBJECTS), child
                )
            if child.get("kind") not in _SUBJECTS or child.get("isImplicit"):
                continue
            declared = _declarator(child, name)
            if declared is None:
                continue
            subject = "::".join(
                (*inside, canonicalize_type_param_references(declared, params))
            )
            if (
                subject in seen
                or not public
                or child.get("explicitlyDeleted")
                or child.get("isInvalid")
            ):
                seen[subject] = None
                continue
            token = name if child["kind"] == "CXXConstructorDecl" else "operator"
            expression = _condition(
                child, token, file, span, unconditional=bool(params)
            )
            seen[subject] = (
                (canonicalize_type_param_references(expression, params), file)
                if expression
                else None
            )

    def enter(
        node: dict[str, Any],
        scope: tuple[str, ...],
        params: tuple[str, ...],
        file: str,
    ) -> None:
        kind = node.get("kind")
        if kind == "CXXRecordDecl":
            record(node, scope, params, file)
        elif kind == "ClassTemplateDecl":
            params = (*params, *_template_parameters(node))
            for field in ast_inner(node):
                if field.get("kind") == "CXXRecordDecl":
                    record(field, scope, params, _loc_file(field, file))
        elif kind == "ClassTemplatePartialSpecializationDecl":
            written = _written_arguments(node)
            if written:
                own = (*params, *_template_parameters(node))
                record(node, scope, own, file, written)

    def walk(node: dict[str, Any], scope: tuple[str, ...], file: str) -> None:
        for child in ast_inner(node):
            file = _loc_file(child, file)
            kind = child.get("kind")
            if (
                kind == "NamespaceDecl"
                and isinstance(child.get("name"), str)
                and child["name"]
            ):
                walk(child, (*scope, child["name"]), file)
            elif kind == "LinkageSpecDecl":
                walk(child, scope, file)
            else:
                enter(child, scope, (), file)

    walk(root, (), "")
    return [(key, *value) for key, value in seen.items() if value is not None]


def public_conditional_explicit(
    entries: list[tuple[str, str, str]] | None,
    headers: list[tuple[str, ...]],
    dirs: list[tuple[str, ...]],
) -> dict[str, str] | None:
    rows = {
        keys.CLANG_EXPLICIT + subject: condition
        for subject, condition, file in entries or ()
        if classify_origin(file, headers, dirs, have_public_set=True)
        == ScopeOrigin.PUBLIC_HEADER
    }
    # An absent native inventory must never be read as an empty inventory.
    return {keys.CLANG_EXPLICIT_ONLY: "1", **rows} if rows else None
