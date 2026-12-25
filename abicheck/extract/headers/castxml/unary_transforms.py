# SPDX-License-Identifier: Apache-2.0
"""Recover top-level CV transforms of specializations absent from the Clang TU."""

from __future__ import annotations

import re
from typing import Any
from xml.etree.ElementTree import Element

from ....model.qualified_name_split import iter_top_level_chars, skip_template_arguments
from ....name_classification import strip_anonymous_type_location
from ..clang.ast_inner import ast_inner
from .context import CastxmlParserContext

_LEADING_CV = re.compile(r"^(?:(?:const|volatile)\s+)+")
_TRAILING_CV = re.compile(r"(?:\b(?:const|volatile)\b\s*)+$")
_CALLABLE_POINTER = re.compile(
    r"[^()]+\(\s*(?P<star>\*)\s*(?:(?:const|volatile)\s*)*\)\s*\("
)


def dependent_cv_aliases(node: dict[str, Any]) -> list[tuple[str, int]]:
    """Prove that a primary's alias applies remove_cv to its sole parameter."""
    children = [c for c in ast_inner(node) if isinstance(c, dict)]
    params = [c for c in children if str(c.get("kind", "")).endswith("ParmDecl")]
    if len(params) != 1 or params[0].get("kind") != "TemplateTypeParmDecl":
        return []
    param_id = params[0].get("id")
    if not isinstance(param_id, str) or not param_id:
        return []
    result: list[tuple[str, int]] = []
    for record in children:
        if record.get("kind") != "CXXRecordDecl" or not record.get(
            "completeDefinition"
        ):
            continue
        for alias in ast_inner(record):
            if not isinstance(alias, dict) or alias.get("kind") not in {
                "TypedefDecl",
                "TypeAliasDecl",
            }:
                continue
            transform = ast_inner(alias)
            if len(transform) != 1 or not isinstance(t := transform[0], dict):
                continue
            if (
                t.get("kind") != "UnaryTransformType"
                or t.get("transformKind") != "remove_cv"
            ):
                continue
            args = ast_inner(t)
            if (
                len(args) != 1
                or not isinstance(arg := args[0], dict)
                or (arg.get("decl") or {}).get("id") != param_id
            ):
                continue
            line = (alias.get("loc") or {}).get("line")
            name = alias.get("name")
            if type(line) is int and isinstance(name, str) and name:
                result.append((name, line))
    return result


def dependent_cv_key(primary: str, name: str, line: int | str) -> str:
    return f"unary-primary:{primary}::{name}:{line}"


def resolves_unary_alias(ctx: CastxmlParserContext, type_id: str) -> bool:
    """Whether an alias chain reaches a transform resolved by the Clang join."""
    if not ctx.vector_spellings:
        return False
    for _ in range(20):
        node = ctx.resolve(type_id)
        if node is None:
            return False
        if node.tag not in {"Typedef", "ElaboratedType", "CvQualifiedType"}:
            return (
                node.tag == "Unimplemented"
                and node.get("type_class") == "UnaryTransform"
                and type_id in ctx.vector_spellings
            )
        type_id = node.get("type", "")
    return False


def recover_dependent_cv(
    alias: Element, owner: Element, scope: str, spellings: dict[str, str]
) -> str | None:
    template = owner.get("name", "")
    head, mark, _ = template.partition("<")
    if not mark or skip_template_arguments(template, len(head)) != len(template):
        return None
    primary = scope.removesuffix(template) + head
    key = dependent_cv_key(primary, alias.get("name", ""), alias.get("line", ""))
    if key not in spellings:
        return None
    argument = template[len(head) + 1 : -1].strip()
    if any(char == "," for _, char in iter_top_level_chars(argument)):
        return None
    if argument.startswith(("(lambda at ", "(lambda:")) and argument.endswith(")"):
        return strip_anonymous_type_location(argument)
    return _remove_cv(argument)


def _remove_cv(argument: str) -> str | None:
    # Keep nested qualifications. A grouped function pointer's CV belongs
    # after its asterisk. Unfamiliar grouped declarators stay unresolved.
    if pointer := _CALLABLE_POINTER.match(argument):
        end = pointer.end("star")
        stop = argument.index(")", end)
        return argument[:end] + argument[stop:]
    if not argument or any(ch in argument for ch in "()[]\"'"):
        return None
    sigils = [(pos, ch) for pos, ch in iter_top_level_chars(argument) if ch in "*&"]
    if sigils and sigils[-1][1] == "&":
        return argument
    if sigils:
        return _TRAILING_CV.sub("", argument).rstrip()
    return _TRAILING_CV.sub("", _LEADING_CV.sub("", argument)).strip()
