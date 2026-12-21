# SPDX-License-Identifier: Apache-2.0
"""Written C++20 constructor conditions absent from Clang's JSON AST.

An AST declaration pins the subject, access, file and exact specifier range.
This records a changed spelling as a risk. It never decides whether the
expression evaluates to true for a particular specialization.
"""

from __future__ import annotations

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


def _condition(
    ctor: dict[str, Any],
    name: str,
    file: str,
    span: Callable[[str, int, int], str | None],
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
    if not isinstance(start, int) or not isinstance(stop, int) or start >= stop:
        return None
    if span(file, stop, stop + len(name.encode())) != name:
        return None
    text = span(file, start, stop)
    # The narrow specifier lexer does not handle literals, continuations
    # or preprocessor directives. Never compare unselected branches.
    if not text or any(c in text for c in ('"', "'", "#", "\\", "\ufffd")):
        return None
    tokens = _tokens(text)
    if (
        tokens.count("explicit") != 1
        or classify_specifier_tokens(tokens) != "dependent"
    ):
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


def conditional_explicit_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Read named namespace-scope records, including primary class templates.

    Never mix a pattern with its implicit specializations, or pair constrained
    overloads sharing a parameter list by declaration order.
    """
    span = source_span_reader()
    seen: dict[str, tuple[str, str] | None] = {}

    def record(
        node: dict[str, Any], scope: tuple[str, ...], params: tuple[str, ...], file: str
    ) -> None:
        name = node.get("name")
        if (
            not isinstance(name, str)
            or not name
            or not node.get("completeDefinition")
            or node.get("isInvalid")
        ):
            return
        public = node.get("tagUsed") in ("struct", "union")
        for child in ast_inner(node):
            file = _loc_file(child, file)
            if child.get("kind") == "AccessSpecDecl":
                public = child.get("access") == "public"
            if child.get("kind") != "CXXConstructorDecl" or child.get("isImplicit"):
                continue
            args = [
                (arg.get("type") or {}).get("qualType", "")
                for arg in ast_inner(child)
                if arg.get("kind") == "ParmVarDecl"
            ]
            if not all(isinstance(t, str) and t for t in args):
                continue
            if child.get("variadic"):
                args.append("...")
            signature = canonicalize_type_param_references(", ".join(args), params)
            subject = "::".join((*scope, name, name)) + f"({signature})"
            if (
                subject in seen
                or not public
                or child.get("explicitlyDeleted")
                or child.get("isInvalid")
            ):
                seen[subject] = None
                continue
            expression = _condition(child, name, file, span)
            seen[subject] = (
                (canonicalize_type_param_references(expression, params), file)
                if expression
                else None
            )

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
            elif kind == "CXXRecordDecl":
                record(child, scope, (), file)
            elif kind == "ClassTemplateDecl":
                fields = ast_inner(child)
                params = tuple(
                    str(p.get("name") or "")
                    for p in fields
                    if p.get("kind") in _TEMPLATE_PARAMETERS
                )
                for field in fields:
                    if field.get("kind") == "CXXRecordDecl":
                        record(field, scope, params, _loc_file(field, file))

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
