# SPDX-License-Identifier: Apache-2.0
"""What a template declares besides its pattern's signature: its parameter
list, its written specializations and the bodies of its functions.

Rows of ``model/source_name_table`` (``template-params``,
``template-specializations`` and ``template-bodies``), read from a Clang AST
for :mod:`.source_names`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ....buildsource.source_extractors.clang_nodes import _param_ids, _subtree_hash
from ....model import source_name_table as keys
from ...declaration_provenance import is_system_header
from .ast_inner import ast_inner
from .attributes import _function_qualifiers
from .concept_constraints import (
    _is_expression,
    _is_template_parameter_pack,
    _type_param_names,
    _without_auto_constraints,
)
from .expr import _initializer_value
from .qualifiers import clang_noexcept_value
from .template_default_entries import positional_spelling

__all__ = [
    "CLASS_SPECIALIZATIONS",
    "add_function_head",
    "is_written_specialization",
    "merge_parameters",
    "parameter_kinds",
    "public_member_names",
    "specialization_arguments",
    "template_body",
    "unnamed_spelling",
    "written_specialization",
]

CLASS_SPECIALIZATIONS = frozenset(
    {"ClassTemplatePartialSpecializationDecl", "ClassTemplateSpecializationDecl"}
)
_METHODS = frozenset({"CXXMethodDecl", "CXXConversionDecl", "CXXConstructorDecl"})
_BODIES = frozenset({"CompoundStmt", "CXXTryStmt"})
#: Nodes whose ``name`` is a template parameter's.
_PARAMETER_REFERENCES = frozenset({"NonTypeTemplateParmDecl", "SizeOfPackExpr"})
#: An unnamed entity's spelling holds its file and line.
_UNNAMED = re.compile(r"\((?:unnamed|anonymous|lambda)\b[^()]*\)")

Levels = tuple[tuple[str, ...], ...]


def unnamed_spelling(spelled: str) -> str:
    """*spelled* without the file and line of an unnamed entity."""
    return _UNNAMED.sub("(unnamed)", spelled)


def _type_text(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


#: A width that is a name, but not a parameter's position or a constant.
_BORROWED_WIDTH = re.compile(r"\b_BitInt\((?!type-param-)[A-Za-z_]\w*\)")


def parameter_kinds(children: list[Any], levels: Levels) -> list[str]:
    """One item per template parameter: ``type``, ``template`` or the type of a
    constant, then ``...`` for a pack and ``=`` for a default."""
    out = []
    for child in children:
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if kind == "TemplateTypeParmDecl":
            text = "type"
        elif kind == "TemplateTemplateParmDecl":
            text = "template"
        elif kind == "NonTypeTemplateParmDecl":
            # ``std::size_t`` and ``unsigned long`` take the same arguments.
            resolved = (child.get("type") or {}).get("desugaredQualType")
            written = _without_auto_constraints(resolved or _type_text(child))
            text = positional_spelling(written, levels)
        else:
            continue
        if _is_template_parameter_pack(child):
            text = text.removesuffix("...").rstrip() + "..."
        elif "defaultArg" in child or (
            kind == "NonTypeTemplateParmDecl" and ast_inner(child)
        ):
            text += "="
        out.append(text)
    return out


def merge_parameters(seen: list[str], again: list[str]) -> list[str]:
    """The parameter list two declarations of one template give: a default may
    stand on either ([temp.param])."""
    if [p.removesuffix("=") for p in seen] != [p.removesuffix("=") for p in again]:
        return seen
    return [max(a, b, key=len) for a, b in zip(seen, again, strict=True)]


def _is_constrained(declaration: dict[str, Any], node: dict[str, Any]) -> bool:
    """Whether a type-constraint or requires-clause limits the template
    *declaration* or its function *node*."""
    parameters = [
        c
        for c in ast_inner(declaration)
        if isinstance(c, dict) and c.get("kind") == "TemplateTypeParmDecl"
    ]
    return any(
        _is_expression(child)
        for owner in (declaration, node, *parameters)
        for child in ast_inner(owner)
    )


def add_function_head(
    heads: list[list[list[str]]],
    declaration: dict[str, Any],
    node: dict[str, Any],
    levels: Levels,
) -> None:
    """Add to *heads* what a use of a templated function meets besides its
    type: ``[template parameters, flags]``. Two templates can differ in it alone."""
    function_qualifiers = _function_qualifiers(_type_text(node))
    kinds = (
        parameter_kinds(ast_inner(declaration), levels)
        if declaration.get("kind") == "FunctionTemplateDecl"
        else []
    )
    flags = [
        flag
        for flag, stated in (
            ("constrained", _is_constrained(declaration, node)),
            (
                "static",
                node.get("kind") == "CXXMethodDecl"
                and node.get("storageClass") == "static",
            ),
        )
        if stated
    ]
    if (noexcept := clang_noexcept_value(node, function_qualifiers)) is not False:
        flags.append("noexcept" if noexcept else "noexcept?")
    for head in heads:
        if head[1] != flags:
            continue
        merged = merge_parameters(head[0], kinds)
        if merge_parameters(kinds, head[0]) == merged:
            head[0] = merged
            return
    heads.append([kinds, flags])


def _place(node: dict[str, Any]) -> tuple[Any, ...]:
    loc = node.get("loc") or {}
    return tuple(
        (part or {}).get("offset")
        for part in (loc, loc.get("spellingLoc"), loc.get("expansionLoc"))
    )


def is_written_specialization(node: dict[str, Any]) -> bool:
    """Whether *node* is a specialization's own definition.

    An explicit instantiation's members, its injected name included, sit in the
    pattern it instantiates; a written specialization holds its own.
    """
    return any(
        isinstance(child, dict)
        and child.get("kind") == "CXXRecordDecl"
        and child.get("isImplicit")
        and _place(child) == _place(node)
        for child in ast_inner(node)
    )


def _argument(node: dict[str, Any], levels: Levels) -> str:
    if node.get("isPack"):
        # An element that is an expansion says so itself: ``int, Ts...``.
        parts = [part for part in ast_inner(node) if isinstance(part, dict)]
        return ", ".join(_argument(part, levels) for part in parts)
    if spelled := _type_text(node):
        # Clang 22 emits value-parameter for nested non-type arguments.
        text = positional_spelling(spelled, levels).replace(
            "value-parameter-0-", "type-param-"
        )
        return keys.positional_parameters(text)
    if "value" in node:
        return str(node["value"])
    expression = next((c for c in ast_inner(node) if isinstance(c, dict)), {})
    expansion = "..." if expression.get("kind") == "PackExpansionExpr" else ""
    if expansion:
        expression = next(iter(ast_inner(expression)), {})
    named = (expression.get("referencedDecl") or {}).get("name")
    return (positional_spelling(str(named), levels) if named else "?") + expansion


def _borrowed_width(arguments: str, node: dict[str, Any], levels: Levels) -> str:
    """*arguments* without a name an alias template gave the width it passes on.

    Clang prints ``Signed<Count>`` as ``_BitInt(Size)`` when the alias calls its
    parameter ``Size``, and says no more about the operand. It is the one
    constant *node* deduces, or an unknown one of several.
    """
    constants = [
        str(child.get("name"))
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "NonTypeTemplateParmDecl"
    ]
    width = constants[0] if len(constants) == 1 else "type-param-?"
    return _BORROWED_WIDTH.sub(
        lambda match: f"_BitInt({positional_spelling(width, levels)})", arguments
    )


def specialization_arguments(node: dict[str, Any], levels: Levels) -> list[str]:
    """The template arguments *node* specializes its template for."""
    return [
        _borrowed_width(_argument(child, levels), node, levels)
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "TemplateArgument"
    ]


def _positional(node: Any, levels: Levels) -> Any:
    """*node* with every template parameter it names replaced by its position."""
    if isinstance(node, list):
        return [_positional(child, levels) for child in node]
    if not isinstance(node, dict):
        return node
    out = {
        key: positional_spelling(value, levels)
        if key in ("qualType", "desugaredQualType")
        else _positional(value, levels)
        if isinstance(value, (dict, list))
        else value
        for key, value in node.items()
    }
    if node.get("kind") in _PARAMETER_REFERENCES and node.get("name"):
        out["name"] = positional_spelling(str(node["name"]), levels)
    return out


def _supplied(initializer: dict[str, Any]) -> bool:
    """Whether clang added a constructor initializer for a default one."""
    values = [c for c in ast_inner(initializer) if isinstance(c, dict)]
    return not values or values[0].get("kind") == "CXXDefaultInitExpr"


def template_body(node: dict[str, Any], levels: Levels, file: str) -> str | None:
    """A fingerprint of the body a templated function's pattern has, or ``None``
    when it is only declared, defaulted or in a toolchain header.

    Names of parameters and locals, and locations, do not move it.
    """
    if node.get("explicitlyDefaulted") or is_system_header(file):
        return None
    parts = [
        child
        for child in ast_inner(node)
        if isinstance(child, dict)
        and (
            child.get("kind") in _BODIES
            or (child.get("kind") == "CXXCtorInitializer" and not _supplied(child))
        )
    ]
    if not any(part.get("kind") in _BODIES for part in parts):
        return None
    body = parts[0] if len(parts) == 1 else {"kind": "Body", "inner": parts}
    digest = _subtree_hash(_positional(body, levels), _param_ids(node), file=file)
    return digest.rpartition(":")[2][:16]


def _constant(node: dict[str, Any], levels: Levels) -> str:
    return _initializer_value(_positional(node, levels)) or ""


#: Members whose name counts and whose content other rows or records state. An
#: ``IndirectFieldDecl`` is what an unnamed struct or union declares here.
_NAMED_ONLY = frozenset(
    {
        "ClassTemplateDecl",
        "FunctionTemplateDecl",
        "IndirectFieldDecl",
        "TypeAliasTemplateDecl",
        "UsingDecl",
        "VarTemplateDecl",
    }
)


def _member(node: dict[str, Any], levels: Levels, file: str) -> list[list[str]]:
    kind, name = node.get("kind"), str(node.get("name") or "")
    spelled = unnamed_spelling(positional_spelling(_type_text(node), levels))
    if name and kind in _NAMED_ONLY:
        return [["other", name.rpartition("::")[2], ""]]
    if node.get("isImplicit"):
        return []
    if kind == "FieldDecl":
        return [["field", name, spelled]]
    if kind == "VarDecl":
        return [["constant", name, f"{spelled} = {_constant(node, levels)}"]]
    if kind == "EnumDecl":
        return [
            ["enumerator", str(c.get("name")), _constant(c, levels)]
            for c in ast_inner(node)
            if isinstance(c, dict) and c.get("kind") == "EnumConstantDecl"
        ]
    if kind in {"TypeAliasDecl", "TypedefDecl"}:
        return [["type", name, spelled]]
    if kind == "CXXRecordDecl" and name:
        return [["other", name, ""]]
    if kind in _METHODS:
        body = template_body(node, levels, file) if levels[0] else None
        return [["function", name, spelled]] + (
            [["body", f"{name} {spelled}", body]] if body else []
        )
    return []


_NAMED_MEMBERS = frozenset(
    {
        "FieldDecl",
        "IndirectFieldDecl",
        "VarDecl",
        "CXXMethodDecl",
        "CXXConversionDecl",
        "FunctionTemplateDecl",
        "EnumDecl",
        "TypeAliasDecl",
        "TypedefDecl",
        "TypeAliasTemplateDecl",
        "CXXRecordDecl",
        "ClassTemplateDecl",
        "VarTemplateDecl",
        "UsingDecl",
    }
)


def public_member_names(node: dict[str, Any]) -> list[str]:
    """What a client may name in the class definition *node*; ``""`` stands for
    the members its bases bring."""
    out = {""} if node.get("bases") else set()
    access = "private" if node.get("tagUsed") == "class" else "public"
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if kind == "AccessSpecDecl":
            access = str(child.get("access") or access)
        if (
            kind not in _NAMED_MEMBERS
            or access != "public"
            or child.get("explicitlyDeleted")
            or (child.get("isImplicit") and kind != "IndirectFieldDecl")
        ):
            continue
        out.add(str(child.get("name") or "").rpartition("::")[2])
        if kind == "EnumDecl" and not child.get("scopedEnumTag"):
            out |= {
                str(c.get("name"))
                for c in ast_inner(child)
                if isinstance(c, dict) and c.get("kind") == "EnumConstantDecl"
            }
    if not node.get("bases"):
        out.discard("")
    return sorted(out)


def written_specialization(
    node: dict[str, Any], levels: Levels, file: str
) -> tuple[str, str] | None:
    """``(arguments, members)`` of a class template specialization the header
    writes out, or ``None`` for an explicit instantiation or a declaration.

    An explicit specialization's functions are ordinary ones, compared by
    their own records; only a partial one's bodies are listed here.
    """
    if not node.get("completeDefinition") or not is_written_specialization(node):
        return None
    children = [c for c in ast_inner(node) if isinstance(c, dict)]
    own = (_type_param_names(children), *levels)
    members = [
        ["base", positional_spelling(_type_text(base), own), str(base.get("access"))]
        for base in node.get("bases") or ()
        if isinstance(base, dict)
    ]
    access = "private" if node.get("tagUsed") == "class" else "public"
    for child in children:
        if child.get("kind") == "AccessSpecDecl":
            access = str(child.get("access") or access)
        for member in _member(child, own, file):
            if access != "public" and member[0] != "body":
                member[0] = keys.HIDDEN_MEMBER + member[0]
            members.append(member)
    return ", ".join(specialization_arguments(node, own)), json.dumps(members)
