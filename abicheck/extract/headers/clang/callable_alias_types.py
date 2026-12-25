# SPDX-License-Identifier: Apache-2.0
"""Clang's resolved type for an alias to a direct callable pointer."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

from ....model.declarator_qualifiers import canonicalize_literal_exception_suffix
from ..cxx_literal_scan import blank_cxx_literals
from .ast_inner import ast_inner

_ALIAS_KINDS = {"TypedefDecl", "TypeAliasDecl"}
_SCOPES = {"NamespaceDecl", "CXXRecordDecl"}
_LINKAGE = {"LinkageSpecDecl", "ExternCContextDecl"}
_DECLARATOR_WRAPPERS = frozenset({"QualType", "ParenType"})
_TYPE_WRAPPERS = _DECLARATOR_WRAPPERS | {"ElaboratedType", "TypedefType"}
_CV_UNQUALIFIED_TYPE_WRAPPERS = _TYPE_WRAPPERS - {"QualType"}
_POINTER_ARITY = {"PointerType": 1, "MemberPointerType": 2}


def _unwrapped(
    node: dict[str, Any], wrappers: frozenset[str] = _TYPE_WRAPPERS
) -> dict[str, Any]:
    """Follow only wrappers of the current declarator."""
    while node.get("kind") in wrappers:
        children = ast_inner(node)
        if len(children) != 1:
            return {}
        node = children[0]
    return node


def callable_pointer_prototype(
    alias: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    roots = ast_inner(alias)
    if len(roots) != 1:
        return None
    pointer = _unwrapped(roots[0])
    kind = pointer.get("kind")
    slots = ast_inner(pointer)
    if kind not in _POINTER_ARITY or len(slots) != _POINTER_ARITY[kind]:
        return None
    # A member pointer's first type is its owner. The last is its pointee.
    prototype = _unwrapped(slots[-1], _DECLARATOR_WRAPPERS)
    return (kind, prototype) if prototype.get("kind") == "FunctionProtoType" else None


def _record_id(
    node: dict[str, Any], wrappers: frozenset[str] = _TYPE_WRAPPERS
) -> str | None:
    record = _unwrapped(node, wrappers)
    if record.get("kind") != "RecordType":
        return None
    record_id = record.get("decl", {}).get("id")
    return record_id if isinstance(record_id, str) else None


def record_alias_target_id(
    alias: dict[str, Any], *, cv_unqualified: bool = False
) -> str | None:
    """Read the record ID of the compiler-resolved type alias."""
    roots = ast_inner(alias)
    if len(roots) != 1:
        return None
    wrappers = _CV_UNQUALIFIED_TYPE_WRAPPERS if cv_unqualified else _TYPE_WRAPPERS
    wrappers = wrappers | {"SubstTemplateTypeParmType"}
    target = _unwrapped(roots[0], wrappers)
    while target.get("kind") == "TemplateSpecializationType":
        children = ast_inner(target)
        if (
            not children
            or target.get("isDependent")
            or not all(isinstance(child, dict) for child in children)
        ):
            return None
        # Clang appends the substituted type or concrete record after the arguments.
        # A record-valued argument alone says nothing about the alias target.
        if children[-1].get("kind") == "TemplateArgument" or any(
            child.get("kind") != "TemplateArgument" for child in children[:-1]
        ):
            return None
        result = children[-1]
        if target.get("isAlias") is not True and (
            result.get("kind") != "RecordType"
            or not isinstance(declaration := result.get("decl"), dict)
            or declaration.get("kind") != "ClassTemplateSpecializationDecl"
        ):
            return None
        target = _unwrapped(result, wrappers)
    return _record_id(target, wrappers)


def member_pointer_owner_id(alias: dict[str, Any]) -> tuple[str, bool] | None:
    """Get the record ID and flag one outer pointer or reference."""
    roots = ast_inner(alias)
    if len(roots) != 1:
        return None
    pointer = _unwrapped(roots[0])
    indirect = pointer.get("kind") in {
        "PointerType",
        "LValueReferenceType",
        "RValueReferenceType",
    }
    if indirect:
        pointees = ast_inner(pointer)
        if len(pointees) != 1:
            return None
        pointer = _unwrapped(pointees[0])
    slots = ast_inner(pointer)
    if pointer.get("kind") != "MemberPointerType" or len(slots) != 2:
        return None
    owner_id = _record_id(slots[0])
    return (owner_id, indirect) if owner_id is not None else None


class CallableQualifiers(NamedTuple):
    ref: str
    nonthrowing: bool
    emitted_exception: str = ""

    @property
    def exception_suffix(self) -> str:
        return " noexcept" if self.nonthrowing else ""

    @property
    def suffix(self) -> str:
        return self.ref + self.exception_suffix


def _terminal_noexcept_expression(spelling: str) -> str:
    if not spelling.endswith(")"):
        return ""
    # Clang also prints nested exception expressions and parentheses in quoted
    # literals. Find the opening parenthesis belonging to the final token.
    masked = blank_cxx_literals(spelling)
    depth = 0
    for index in range(len(masked) - 1, -1, -1):
        if masked[index] == ")":
            depth += 1
        elif masked[index] == "(":
            depth -= 1
            if depth == 0:
                head = spelling[:index].rstrip()
                keyword = " noexcept"
                return (
                    spelling[len(head) - len(keyword) :]
                    if head.endswith(keyword)
                    else ""
                )
    return ""


def callable_pointer_qualifiers(proto: dict[str, Any]) -> CallableQualifiers | None:
    """Read the ref and terminal exception qualifiers that Clang resolved."""
    ref = proto.get("refQualifier", "")
    if ref not in ("", "&", "&&"):
        return None
    suffix = f" {ref}" if ref else ""
    spec = proto.get("exceptionSpec")
    if spec is None:
        return CallableQualifiers(suffix, False)
    if spec != "noexcept":
        return None
    spelling = (proto.get("type") or {}).get("qualType") or ""
    canonical = canonicalize_literal_exception_suffix(spelling)
    if canonical.endswith(" noexcept"):
        return CallableQualifiers(suffix, True)
    if canonical != spelling:
        return CallableQualifiers(suffix, False)
    value = proto.get("conditionEvaluatesTo")
    if isinstance(value, bool) and (
        expression := _terminal_noexcept_expression(spelling)
    ):
        return CallableQualifiers(suffix, value, expression)
    return None


def named_aliases(
    node: dict[str, Any],
    scope: tuple[str, ...] = (),
    *,
    inline_namespaces: bool = True,
) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    """Aliases with their scoped names; without *inline_namespaces*, as CastXML
    scopes them: it gives a member of ``n::v1`` the context ``n``."""
    return named_type_declarations(node, scope, inline_namespaces=inline_namespaces)


def named_type_declarations(
    node: dict[str, Any],
    scope: tuple[str, ...] = (),
    *,
    include_records: bool = False,
    include_unnamed_namespaces: bool = False,
    inline_namespaces: bool = True,
) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    """Walk named types, optionally marking unnamed namespace components as empty."""
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        name = child.get("name")
        if not isinstance(name, str):
            name = ""
        local = name and not child.get("isImplicit")
        if local and (
            kind in _ALIAS_KINDS
            or include_records
            and kind in {"CXXRecordDecl", "RecordDecl", "EnumDecl"}
        ):
            yield (*scope, name), child
        unnamed = (
            include_unnamed_namespaces
            and kind == "NamespaceDecl"
            and not name
            and not child.get("isImplicit")
        )
        if (
            unnamed
            or local
            and (kind in _SCOPES or include_records and kind == "RecordDecl")
        ):
            named = inline_namespaces or not child.get("isInline")
            yield from named_type_declarations(
                child,
                (*scope, name) if named or kind != "NamespaceDecl" else scope,
                include_records=include_records,
                include_unnamed_namespaces=include_unnamed_namespaces,
                inline_namespaces=inline_namespaces,
            )
        elif kind in _LINKAGE:
            yield from named_type_declarations(
                child,
                scope,
                include_records=include_records,
                include_unnamed_namespaces=include_unnamed_namespaces,
                inline_namespaces=inline_namespaces,
            )


def _resolved_callable_alias_type(alias: dict[str, Any]) -> str | None:
    pointer = callable_pointer_prototype(alias)
    if (
        pointer is None
        or (qualifiers := callable_pointer_qualifiers(pointer[1])) is None
    ):
        return None
    fields = alias.get("type") or {}
    target = fields.get("desugaredQualType")
    if (
        not target
        and _unwrapped(ast_inner(alias)[0], _DECLARATOR_WRAPPERS).get("kind")
        in _POINTER_ARITY
    ):
        target = fields.get("qualType")
    if not isinstance(target, str) or not target:
        return None
    expression = qualifiers.emitted_exception
    if not expression:
        return target
    if not target.endswith(expression):
        return None
    return target.removesuffix(expression) + qualifiers.exception_suffix


def resolved_callable_alias_targets(root: dict[str, Any]) -> dict[str, str]:
    """Qualified alias name to its compiler-resolved direct callable type."""
    seen: set[str] = set()
    targets: dict[str, str] = {}
    for scope, alias in named_aliases(root):
        name = "::".join(scope)
        if name in seen:
            targets.pop(name, None)
        elif (target := _resolved_callable_alias_type(alias)) is not None:
            targets[name] = target
        seen.add(name)
    return targets
