# SPDX-License-Identifier: Apache-2.0
"""Recover direct scalar arguments of canonicalized member alias templates."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from .ast_inner import ast_inner
from .template_decl_walk import is_template_parameter_pack


@dataclass(frozen=True)
class _ValueShape:
    template: str
    value_type: str
    reference: str
    pack: bool
    enum_id: str | None


class _TypeShape(NamedTuple):
    reference: str
    slot: tuple[int, int]


@dataclass(frozen=True)
class _AliasShape:
    template: str
    owner: str
    owner_id: str
    values: tuple[_ValueShape | _TypeShape, ...]


class _Parameter(NamedTuple):
    reference: str
    value_type: str | None
    pack: bool


@dataclass(frozen=True)
class _MemberAlias:
    shape: _AliasShape
    parameters: tuple[_Parameter, ...]


ScalarMemberAliases = dict[tuple[str, str], _MemberAlias | None]


class _BoundScalar(NamedTuple):
    reference: str
    pack: bool


class _BoundType(NamedTuple):
    slot: tuple[int, int]


def _canonical_type(node: dict[str, Any]) -> str | None:
    info = node.get("type") or {}
    spelling = info.get("desugaredQualType") or info.get("qualType")
    return spelling if isinstance(spelling, str) and spelling else None


def _child_type(node: dict[str, Any], kind: str) -> dict[str, Any] | None:
    children = ast_inner(node)
    while len(children) == 1 and isinstance(child := children[0], dict):
        if child.get("kind") == kind:
            return child
        if child.get("kind") != "ElaboratedType":
            break
        children = ast_inner(child)
    return None


def _arguments(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        item
        for child in ast_inner(node)
        if child.get("kind") == "TemplateArgument"
        for item in (ast_inner(child) if child.get("isPack") else (child,))
    ]


def _scalar_node(argument: dict[str, Any]) -> dict[str, Any] | None:
    substitution = _child_type(argument, "SubstNonTypeTemplateParmExpr")
    if substitution is None:
        return _child_type(argument, "DeclRefExpr")
    parts = ast_inner(substitution)
    if (
        len(parts) == 2
        and isinstance(parts[0], dict)
        and parts[0].get("kind") == "NonTypeTemplateParmDecl"
        and isinstance(operand := parts[1], dict)
        and operand.get("kind") == "DeclRefExpr"
    ):
        return operand
    return None


def _value_shape(argument: dict[str, Any]) -> _ValueShape | None:
    expansion = _child_type(argument, "PackExpansionType")
    wrapper = _child_type(expansion or argument, "TemplateSpecializationType")
    if wrapper is None or len(args := _arguments(wrapper)) != 2:
        return None
    scalar = _scalar_node(args[1])
    template = wrapper.get("templateName")
    value_type = _canonical_type(args[0])
    if scalar is None or not isinstance(template, str) or not value_type:
        return None
    reference = scalar.get("referencedDecl") or {}
    reference_id = reference.get("id")
    enum = _child_type(args[0], "EnumType")
    decl_id = ((enum or {}).get("decl") or {}).get("id")
    enum_id = decl_id if isinstance(decl_id, str) else None
    scalar_type = _canonical_type(scalar)
    if (
        reference.get("kind") != "NonTypeTemplateParmDecl"
        or not isinstance(reference_id, str)
        or scalar_type is None
        or (
            scalar_type != value_type
            and not (enum_id and value_type.endswith(f"::{scalar_type}"))
        )
    ):
        return None
    return _ValueShape(
        template, value_type, reference_id, expansion is not None, enum_id
    )


def _type_shape(argument: dict[str, Any]) -> _TypeShape | None:
    parameter = _child_type(argument, "TemplateTypeParmType")
    if parameter is None or parameter.get("containsUnexpandedPack"):
        return None
    reference = (parameter.get("decl") or {}).get("id")
    depth, index = parameter.get("depth"), parameter.get("index")
    if (
        not isinstance(reference, str)
        or type(depth) is not int
        or type(index) is not int
    ):
        return None
    return _TypeShape(reference, (depth, index))


def _alias_shape(container: dict[str, Any]) -> _AliasShape | None:
    """Read a record-keyed type with wrapped values and forwarded types."""
    outer = _child_type(container, "TemplateSpecializationType")
    if outer is None or len(args := _arguments(outer)) < 2:
        return None
    record = _child_type(args[0], "RecordType")
    template = outer.get("templateName")
    if (
        not isinstance(template, str)
        or record is None
        or not (owner := _canonical_type(record))
    ):
        return None
    owner_id = (record.get("decl") or {}).get("id")
    if not isinstance(owner_id, str):
        return None
    values = []
    for arg in args[1:]:
        if (value := _type_shape(arg) or _value_shape(arg)) is None:
            return None
        values.append(value)
    return _AliasShape(template, owner, owner_id, tuple(values))


def _definitions(nodes: list[dict[str, Any]]) -> tuple[_Parameter, ...] | None:
    parameters = []
    for node in nodes:
        reference, value_type = node.get("id"), _canonical_type(node)
        if ast_inner(node) or not isinstance(reference, str):
            return None
        kind, pack = node.get("kind"), is_template_parameter_pack(node)
        if kind == "TemplateTypeParmDecl" and not pack:
            parameters.append(_Parameter(reference, None, False))
        elif kind == "NonTypeTemplateParmDecl" and value_type:
            parameters.append(_Parameter(reference, value_type, pack))
        else:
            return None
    return tuple(parameters) if not any(p.pack for p in parameters[:-1]) else None


def _register_alias(
    index: ScalarMemberAliases, node: dict[str, Any], owner_id: str
) -> None:
    children = ast_inner(node)
    name = node.get("name")
    if (
        len(children) < 2
        or not isinstance(name, str)
        or children[-1].get("kind") != "TypeAliasDecl"
    ):
        return
    parameters = _definitions(children[:-1])
    if not parameters or all(parameter.value_type is None for parameter in parameters):
        return
    shape = _alias_shape(children[-1])
    if shape is None or shape.owner_id != owner_id:
        return
    forwarded = {
        _Parameter(v.reference, v.value_type, v.pack)
        if isinstance(v, _ValueShape)
        else _Parameter(v.reference, None, False)
        for v in shape.values
    }
    if forwarded != set(parameters):
        return
    alias = _MemberAlias(shape, parameters)
    key = shape.owner_id, name
    if index.setdefault(key, alias) != alias:
        index[key] = None


def scalar_member_aliases(root: dict[str, Any]) -> ScalarMemberAliases:
    """Index direct scalar aliases declared in non-template records."""
    aliases: ScalarMemberAliases = {}
    pending: list[tuple[dict[str, Any], str | None]] = [(root, None)]
    while pending:
        node, owner_id = pending.pop()
        kind = node.get("kind")
        if kind == "TypeAliasTemplateDecl" and owner_id is not None:
            _register_alias(aliases, node, owner_id)
            continue
        if kind in ("NamespaceDecl", "CXXRecordDecl", "RecordDecl"):
            if not node.get("name") or node.get("isImplicit"):
                continue
            decl_id = node.get("id")
            owner_id = (
                decl_id
                if kind != "NamespaceDecl" and isinstance(decl_id, str)
                else None
            )
        elif kind not in ("TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"):
            continue
        pending.extend((child, owner_id) for child in ast_inner(node))
    return aliases


def _matches_template(written: str, canonical: str, scope: str) -> bool:
    canonical = canonical.removeprefix("::")
    if canonical == written.removeprefix("::"):
        return True
    if written.startswith("::"):
        return False
    # Clang prints the alias body's relative qualifier, but the use carries
    # the canonical template name. Relative qualification can start at any
    # enclosing scope of the alias declaration.
    prefix, separator, rest = canonical.rpartition(f"::{written}")
    return (
        bool(separator)
        and not rest
        and (scope == prefix or scope.startswith(f"{prefix}::"))
    )


def _bind_arguments(
    written: tuple[str, ...],
    parameters: tuple[_Parameter, ...],
    names: dict[str, str],
    bindings: dict[str, tuple[str, int, int]],
    types: dict[str, tuple[int, int]],
) -> dict[str, list[_BoundScalar | _BoundType]] | None:
    fixed = len(parameters) - int(parameters[-1].pack)
    if len(written) < fixed or (len(written) > fixed and not parameters[-1].pack):
        return None
    refs: dict[str, list[_BoundScalar | _BoundType]] = {
        p.reference: [] for p in parameters
    }
    for ordinal, operand in enumerate(written):
        formal = parameters[min(ordinal, fixed)]
        if formal.value_type is None:
            if (slot := types.get(operand)) is None:
                return None
            refs[formal.reference].append(_BoundType(slot))
            continue
        pack = operand.endswith("...")
        if pack and not formal.pack:
            return None
        local = names.get(operand.removesuffix("...").rstrip())
        if local is None:
            return None
        expected = formal.value_type + ("..." if pack else "")
        if bindings[local][0] != expected:
            return None
        refs[formal.reference].append(_BoundScalar(local, pack))
    return refs


def _render_value(
    expected: _ValueShape | _TypeShape,
    value: _ValueShape | _TypeShape,
    bound: _BoundScalar | _BoundType,
    bindings: dict[str, tuple[str, int, int]],
    scope: str,
) -> str | None:
    if isinstance(expected, _TypeShape):
        if not isinstance(value, _TypeShape) or not isinstance(bound, _BoundType):
            return None
        if value.slot != bound.slot:
            return None
        depth, ordinal = bound.slot
        return f"type-parameter-{depth}-{ordinal}"
    if not isinstance(value, _ValueShape) or not isinstance(bound, _BoundScalar):
        return None
    if (
        expected.enum_id != value.enum_id
        or (expected.enum_id is None and expected.value_type != value.value_type)
        or bound.pack != value.pack
        or not _matches_template(expected.template, value.template, scope)
        or (value.reference in bindings and value.reference != bound.reference)
    ):
        return None
    _, depth, ordinal = bindings[bound.reference]
    slot = f"non-type-parameter-{depth}-{ordinal}"
    suffix = "..." if value.pack else ""
    return f"{value.template}<{value.value_type}, {slot}>{suffix}"


def resolve_member_scalar_alias(
    argument: dict[str, Any],
    written: tuple[str, tuple[str, ...]],
    names: dict[str, str],
    bindings: dict[str, tuple[str, int, int]],
    types: dict[str, tuple[int, int]],
    aliases: Callable[[], ScalarMemberAliases],
) -> tuple[str, set[str]] | None:
    """Bind the expanded type only when the selected alias's shape agrees."""
    full_name, operands = written
    owner, _, alias = full_name.removeprefix("::").rpartition("::")
    if not owner or (shape := _alias_shape(argument)) is None:
        return None
    if owner != shape.owner and (
        full_name.startswith("::") or not shape.owner.endswith(f"::{owner}")
    ):
        return None
    proof = aliases().get((shape.owner_id, alias))
    scope = shape.owner.rpartition("::")[0]
    if (
        proof is None
        or not _matches_template(proof.shape.template, shape.template, scope)
        or (refs := _bind_arguments(operands, proof.parameters, names, bindings, types))
        is None
    ):
        return None
    expanded = [
        (expected, bound)
        for expected in proof.shape.values
        for bound in refs[expected.reference]
    ]
    if len(expanded) != len(shape.values):
        return None
    rendered = [shape.owner]
    used = set()
    for (expected, bound), value in zip(expanded, shape.values, strict=True):
        if (text := _render_value(expected, value, bound, bindings, scope)) is None:
            return None
        rendered.append(text)
        if isinstance(bound, _BoundScalar):
            used.add(bound.reference)
    return f"{shape.template}<{', '.join(rendered)}>", used
