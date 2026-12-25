# SPDX-License-Identifier: Apache-2.0
"""The head and the class-level facts of a template, from its Clang AST.

A template has no symbol, and CastXML writes no element for one nothing
instantiates, so what a caller may write between its ``<`` and ``>`` and what a
class template's members are is read here. ``source_names`` stores the result
in the positional rows of ``model/source_name_table``.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .ast_inner import ast_inner
from .attributes import _function_qualifiers
from .context import node_file
from .explicit_specifier import explicit_specifier_fact
from .expr import _canonical_expr, _init_expr, _unwrap_expr
from .return_type import return_type
from .source_spans import source_span_reader
from .template_default_entries import _EXPLICIT_INSTANTIATION, positional_spelling
from .template_default_values import (
    bind_references,
    folded_constant,
    folded_integer,
)
from .written_types import resolved_text, unnamed_member_text

Levels = tuple[tuple[str, ...], ...]

_KINDS = {
    "TemplateTypeParmDecl": "type",
    "NonTypeTemplateParmDecl": "value",
    "TemplateTemplateParmDecl": "template",
}

#: Spellings whose substitution fails for some arguments: naming a member of a
#: dependent type, an expression's type, or a detection alias.
_CONDITIONAL = re.compile(r"\btypename\b|\bdecltype\s*\(|\benable_if|\bvoid_t\b")


def spelled_type(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


def _resolved_type(node: dict[str, Any]) -> str:
    written = node.get("type") or {}
    return str(written.get("desugaredQualType") or written.get("qualType") or "")


def _condition(param: dict[str, Any], levels: Levels) -> str:
    """What an argument list must satisfy for this parameter to exist, or ``""``.

    An ``enable_if`` in the type of a non-type parameter or in the default of a
    type parameter does not add a choice for the caller; it restricts the
    parameters before it.
    """
    carrier = param
    if param.get("kind") == "TemplateTypeParmDecl":
        carrier = next(
            (
                c
                for c in ast_inner(param)
                if isinstance(c, dict) and c.get("kind") == "TemplateArgument"
            ),
            {},
        )
    elif param.get("kind") != "NonTypeTemplateParmDecl":
        return ""
    written, resolved = spelled_type(carrier), _resolved_type(carrier)
    positional = positional_spelling(written, levels)
    if "type-param-" not in positional:
        return ""
    if not (_CONDITIONAL.search(written) or _CONDITIONAL.search(resolved)):
        return ""
    return positional


def template_head(children: list[Any], levels: Levels) -> list[dict[str, Any]]:
    """One entry per template parameter: its ``kind``, the ``type`` of a value
    parameter or the nested head of a template parameter, and the ``pack``,
    ``default``, ``named`` and ``condition`` facts that hold."""
    head = []
    for param in children:
        if not isinstance(param, dict) or param.get("kind") not in _KINDS:
            continue
        kind = _KINDS[str(param["kind"])]
        entry: dict[str, Any] = {"kind": kind}
        if kind == "value":
            entry["type"] = positional_spelling(_resolved_type(param), levels)
        elif kind == "template":
            nested = template_head(ast_inner(param), levels)
            for inner in nested:
                inner.pop("named", None)
            entry["type"] = json.dumps(nested, sort_keys=True)
        if param.get("isParameterPack"):
            entry["pack"] = True
        if param.get("defaultArg") is not None:
            entry["default"] = True
        if param.get("name"):
            entry["named"] = True
        if condition := _condition(param, levels):
            entry["condition"] = condition
        head.append(entry)
    return head


def merged_head(
    first: list[dict[str, Any]], second: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The head two declarations of one template give together: a default may be
    written on either."""
    if [e["kind"] for e in first] != [e["kind"] for e in second]:
        return first
    return [{**a, **b} for a, b in zip(first, second, strict=True)]


def _parameters(node: dict[str, Any], levels: Levels) -> str:
    listed = ", ".join(
        positional_spelling(resolved_text(c.get("type") or {}), levels)
        for c in ast_inner(node)
        if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
    )
    qualifiers = " ".join(
        word
        for word in _function_qualifiers(spelled_type(node)).split()
        if word in {"const", "volatile", "&", "&&"}
    )
    return f"({listed}) {qualifiers}".rstrip()


def _expression(
    node: dict[str, Any], levels: Levels, declaration: dict[str, Any] | None = None
) -> str:
    """The value of a constant, or a fingerprint that a template parameter's own
    name does not enter."""
    folded: object = (
        folded_integer(node)
        if declaration is None
        else folded_constant(node, declaration)
    )
    if folded is not None:
        return str(folded)
    for candidate in (node, _unwrap_expr(node)):
        if (value := candidate.get("value")) is not None:
            return str(value).lower() if isinstance(value, bool) else str(value)
    text = positional_spelling(
        json.dumps(_canonical_expr(node), sort_keys=True), levels
    )
    return "expr:" + hashlib.sha256(text.encode()).hexdigest()[:16]


def _alignment(record: dict[str, Any], levels: Levels) -> str:
    """The value or expression of each ``alignas`` on *record*."""
    found = []
    for attribute in ast_inner(record):
        if isinstance(attribute, dict) and attribute.get("kind") == "AlignedAttr":
            operand = _init_expr(attribute)
            found.append("?" if operand is None else _expression(operand, levels))
    return " ".join(sorted(found))


def _is_override(node: dict[str, Any]) -> bool:
    return any(
        isinstance(c, dict) and c.get("kind") in {"OverrideAttr", "FinalAttr"}
        for c in ast_inner(node)
    )


def _enum_values(
    node: dict[str, Any], levels: Levels, known: dict[str, int]
) -> dict[str, str]:
    """The value of each enumerator; a number also enters *known* by its id."""
    values: dict[str, str] = {}
    base, offset = "0", 0
    for constant in ast_inner(node):
        if not isinstance(constant, dict) or constant.get("kind") != "EnumConstantDecl":
            continue
        if (written := _init_expr(constant)) is not None:
            bind_references(written, known)
            base, offset = _expression(written, levels), 0
        text = f"{base}+{offset}"
        if re.fullmatch(r"-?\d+", base):
            known[str(constant.get("id"))] = int(base) + offset
            text = str(int(base) + offset)
        values[str(constant.get("name"))] = text
        offset += 1
    return values


def _static_member(
    member: dict[str, Any], levels: Levels, known: dict[str, int]
) -> list[str]:
    """``[type, value]``; the value only of a constant."""
    written, value = _init_expr(member), ""
    if written is not None and "const" in spelled_type(member).split():
        bind_references(written, known)
        value = _expression(written, levels, member)
        if re.fullmatch(r"-?\d+", value):
            known[str(member.get("id"))] = int(value)
    return [positional_spelling(resolved_text(member.get("type") or {}), levels), value]


def explicit_constructor(node: dict[str, Any], file: str) -> bool | None:
    """Whether a constructor is ``explicit``; ``None`` when its source text does
    not settle it."""
    fact = explicit_specifier_fact(node, default_file=file)
    return bool(fact.value) if fact.is_present else None


def class_member_facts(
    record: dict[str, Any], levels: Levels, file: str
) -> dict[str, Any]:
    """What *record* offers beyond the bases, fields, functions and aliases the
    other template rows carry; a fact that does not hold is left out."""
    virtual: list[str] = []
    methods: dict[str, bool] = {}
    explicit: dict[str, bool] = {}
    variables: dict[str, list[str]] = {}
    enums: dict[str, dict[str, str]] = {}
    known: dict[str, int] = {}
    friends: dict[str, str] = {}
    final = False
    access = "private" if record.get("tagUsed") == "class" else "public"
    for member in ast_inner(record):
        if not isinstance(member, dict):
            continue
        kind, name = member.get("kind"), str(member.get("name") or "")
        if kind == "AccessSpecDecl":
            access = str(member.get("access") or access)
        elif kind == "FinalAttr":
            final = True
        elif kind == "FriendDecl":
            for friend in ast_inner(member):
                if isinstance(friend, dict) and friend.get("kind") == "FunctionDecl":
                    text = f"{friend.get('name')}{_parameters(friend, levels)}"
                    result = str((friend.get("type") or {}).get("qualType") or "")
                    friends[text] = positional_spelling(return_type(result), levels)
        if member.get("isImplicit"):
            continue
        parameters = _parameters(member, levels)
        if member.get("virtual") or _is_override(member):
            slot = "~()" if kind == "CXXDestructorDecl" else name + parameters
            virtual.append(f"{slot} = 0" if member.get("pure") else slot)
        if access != "public":
            continue
        if kind == "CXXMethodDecl":
            methods[name + parameters] = member.get("storageClass") == "static"
        elif kind == "CXXConstructorDecl":
            stated = explicit_constructor(member, file)
            if stated is not None:
                explicit[parameters] = stated
        elif kind == "VarDecl" and name:
            variables[name] = _static_member(member, levels, known)
        elif kind == "EnumDecl":
            enums.setdefault(name, {}).update(_enum_values(member, levels, known))
    facts = {
        "abstract": (record.get("definitionData") or {}).get("isAbstract") is True,
        "align": _alignment(record, levels),
        "final": final,
        "virtual": virtual,
        "static": methods,
        "explicit": explicit,
        "variables": variables,
        "enums": enums,
        "friends": sorted(friends),
        "friend_returns": friends,
    }
    return {key: value for key, value in facts.items() if value}


def class_fields(record: dict[str, Any], levels: Levels) -> list[list[str]]:
    """``[name, type]`` of each data member; a type without a name is spelled
    by its own members, not by its place in the file."""
    fields, unnamed = [], ""
    for child in ast_inner(record):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if kind in {"CXXRecordDecl", "EnumDecl"} and not child.get("name"):
            unnamed = _unnamed_shape(child, levels)
        elif kind == "FieldDecl":
            declared = child.get("type") or {}
            text = spelled_type(child)
            if (shaped := unnamed_member_text(text, unnamed)) == text:
                shaped = positional_spelling(resolved_text(declared), levels)
            fields.append([str(child.get("name") or ""), shaped])
    return fields


def _unnamed_shape(node: dict[str, Any], levels: Levels) -> str:
    if node.get("kind") == "EnumDecl":
        values = _enum_values(node, levels, {})
        return "{" + ", ".join(f"{k} = {v}" for k, v in values.items()) + "}"
    members = "; ".join(f"{t} {n}".rstrip() for n, t in class_fields(node, levels))
    return "{" + members + "}"


def aggregate_facts(record: dict[str, Any]) -> dict[str, Any] | None:
    """The names of the members brace initialization of an aggregate reaches
    (a base by its type), or that a constructor keeps *record* from being one;
    ``None`` for any other class (a private member, a virtual function or a
    base is that reason)."""
    data = record.get("definitionData") or {}
    children = [c for c in ast_inner(record) if isinstance(c, dict)]
    if data.get("isAggregate") is True:
        members = [
            _resolved_type(base)
            for base in record.get("bases") or ()
            if isinstance(base, dict)
        ]
        members += [
            str(c.get("name") or "")
            for c in children
            if c.get("kind") == "FieldDecl"
            and (c.get("name") or not c.get("isBitfield"))
        ]
        if record.get("tagUsed") == "union":
            members = members[:1]
        return {"members": members} if members else None
    inherits = any(c.get("kind") == "ConstructorUsingShadowDecl" for c in children)
    if not data.get("hasUserDeclaredConstructor") and not inherits:
        return None
    return {"constructors": True}


class SpecializationReader:
    """Tells an explicit specialization from an explicit instantiation, which
    clang's JSON writes alike."""

    def __init__(self) -> None:
        self._span = source_span_reader()

    def is_specialization(self, node: dict[str, Any], file: str) -> bool:
        range_ = node.get("range") or {}
        start = (range_.get("begin") or {}).get("offset")
        path = (range_.get("begin") or {}).get("file") or node_file(node, file)
        if not isinstance(start, int) or not isinstance(path, str):
            return False
        # The declaration's own end: a fixed window could pass the end of a file.
        last = range_.get("end") or {}
        stop = last.get("offset")
        if not isinstance(stop, int):
            return False
        stop = min(start + 64, stop + int(last.get("tokLen") or 1))
        text = self._span(path, start, stop)
        return text is not None and _EXPLICIT_INSTANTIATION.match(text) is None
