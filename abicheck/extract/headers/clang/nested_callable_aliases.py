# SPDX-License-Identifier: Apache-2.0
"""Render structural types for nested callable aliases."""

from __future__ import annotations

from typing import Any, NamedTuple

from .ast_inner import ast_inner
from .callable_alias_types import (
    _POINTER_ARITY,
    _TYPE_WRAPPERS,
    named_aliases,
    named_type_declarations,
)

_QUALIFIERS = ("const", "volatile")
_LEAVES = {"BuiltinType", "EnumType", "RecordType"}
_REFERENCES = {"LValueReferenceType": "&", "RValueReferenceType": "&&"}
_PREFIXES = {"PointerType": "*", **_REFERENCES}
_ARRAYS = {"ConstantArrayType", "IncompleteArrayType"}
_MEMBER_VALUE_TARGETS = _LEAVES | _ARRAYS | {"FunctionProtoType"}
_INDIRECTIONS = _PREFIXES.keys() | _ARRAYS | _POINTER_ARITY.keys()
_RESOLVED_WRAPPERS = _TYPE_WRAPPERS | {
    "AttributedType",
    "DecayedType",
    "DecltypeType",
    "PackIndexingType",
    "SubstTemplateTypeParmType",
    "TemplateSpecializationType",
    "UnaryTransformType",
}
_RESOLVED_UNARY_TRANSFORMS = (
    "add_lvalue_reference",
    "add_pointer",
    "add_rvalue_reference",
    "decay",
    "make_signed",
    "make_unsigned",
    "remove_all_extents",
    "remove_const",
    "remove_cv",
    "remove_cvref",
    "remove_extent",
    "remove_pointer",
    "remove_reference_t",
    "remove_volatile",
)
_SWIFT_CONVENTIONS = ("swiftcall", "swiftasynccall")
_EXPLICIT_CONVENTIONS = (
    "ms_abi",
    "sysv_abi",
    "vectorcall",
    "regcall",
    "preserve_most",
    "preserve_all",
    "preserve_none",
    *_SWIFT_CONVENTIONS,
)
_CONVENTION_ATTRIBUTES = tuple(
    f"__attribute__(({name}))" for name in _EXPLICIT_CONVENTIONS
)
_CONVENTION_ATTRIBUTE_PREFIXES = tuple(f"{attr} " for attr in _CONVENTION_ATTRIBUTES)
_CONVENTION_ATTRIBUTE_SUFFIXES = tuple(f" {attr}" for attr in _CONVENTION_ATTRIBUTES)


class _Rendered(NamedTuple):
    spelling: str
    callable_depth: int


class _TypeRequest(NamedTuple):
    node: dict[str, Any]
    declarator: str = ""
    parameter: bool = False


class _Prototype(NamedTuple):
    declarator: str
    suffix: str
    parameters: list[dict[str, Any]]
    result: dict[str, Any]
    variadic: bool


class _FinishPrototype(NamedTuple):
    argument_depth: int


def _unwrap(node: dict[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    qualifiers: set[str] = set()
    while (kind := node.get("kind")) in _RESOLVED_WRAPPERS:
        children = ast_inner(node)
        if kind == "TemplateSpecializationType":
            # Clang emits the substituted alias target or canonical record after the arguments.
            children = [
                child for child in children if child.get("kind") != "TemplateArgument"
            ]
            if node.get("isAlias") is not True and (
                len(children) != 1
                or children[0].get("kind") != "RecordType"
                or (children[0].get("decl") or {}).get("kind")
                != "ClassTemplateSpecializationDecl"
            ):
                return {}, ()
        elif kind in {"DecayedType", "DecltypeType"}:
            # Clang puts the adjusted or deduced type after the written operand.
            if len(children) != 2:
                return {}, ()
            children = children[1:]
        elif kind == "PackIndexingType":
            # A resolved index contributes the selected type after the pack and
            # the evaluated index. A dependent pack lists only the operands.
            if (
                node.get("isDependent") is True
                or len(children) != 3
                or children[1].get("kind") != "ConstantExpr"
            ):
                return {}, ()
            children = children[2:]
        elif kind == "UnaryTransformType":
            # Clang records the original type followed by the concrete result.
            if len(children) != 2:
                return {}, ()
            if node.get("transformKind") not in _RESOLVED_UNARY_TRANSFORMS:
                spelling = (node.get("type") or {}).get("qualType")
                if (
                    not isinstance(spelling, str)
                    or not spelling.startswith("__underlying_type(")
                    or children[1].get("kind") != "BuiltinType"
                ):
                    return {}, ()
            children = children[1:]
        elif kind == "AttributedType":
            spelling = (node.get("type") or {}).get("qualType")
            if (
                not isinstance(spelling, str)
                or not (
                    spelling.startswith(_CONVENTION_ATTRIBUTE_PREFIXES)
                    or spelling.endswith(_CONVENTION_ATTRIBUTE_SUFFIXES)
                )
                or len(children) not in (1, 2)
            ):
                return {}, ()
            # Clang emits the equivalent type last, including the ABI if it differs.
            children = children[-1:]
        if len(children) != 1:
            return {}, ()
        if kind == "QualType":
            value = node.get("qualifiers")
            if not isinstance(value, str) or set(value.split()).difference(_QUALIFIERS):
                return {}, ()
            qualifiers.update(value.split())
        node = children[0]
    return node, tuple(word for word in _QUALIFIERS if word in qualifiers)


def _leaf_spelling(
    node: dict[str, Any], named_types: dict[str, str] | None
) -> str | None:
    if named_types is not None and node.get("kind") != "BuiltinType":
        return named_types.get((node.get("decl") or {}).get("id", ""))
    spelling = (node.get("type") or {}).get("qualType")
    if not isinstance(spelling, str) or not spelling:
        return None
    if node.get("kind") != "BuiltinType" and (
        not (node.get("decl") or {}).get("name") or "(" in spelling
    ):
        return None  # An anonymous or local type needs cross-snapshot identity.
    return spelling


def _prototype_suffix(proto: dict[str, Any]) -> str | None:
    ref = proto.get("refQualifier", "")
    spec = proto.get("exceptionSpec")
    if ref not in ("", "&", "&&") or spec not in (None, "noexcept"):
        return None
    convention = proto.get("cc")
    if convention not in ("cdecl", *_EXPLICIT_CONVENTIONS) or any(
        attribute in proto
        for attribute in ("restrict", "noreturn", "producesResult", "regParm")
    ):
        return None
    if convention in _SWIFT_CONVENTIONS:
        # Swift parameter roles appear in the prototype spelling, beyond its child types.
        spelling = (proto.get("type") or {}).get("qualType")
        if not isinstance(spelling, str) or "__attribute__((swift_" in spelling:
            return None
    # Clang emits this Boolean for both evaluated exception states. A bare
    # noexcept carries the exception kind without a condition.
    value = proto.get("conditionEvaluatesTo", True)
    if spec == "noexcept" and not isinstance(value, bool):
        return None
    parts = [word for word in _QUALIFIERS if proto.get(word) is True]
    if ref:
        parts.append(ref)
    if spec == "noexcept" and value:
        parts.append("noexcept")
    return " " + " ".join(parts) if parts else ""


def _pointer_declarator(prefix: str, cv: tuple[str, ...], declarator: str) -> str:
    pointer = prefix + " ".join(cv)
    if cv and declarator:
        return f"{pointer} {declarator}"
    return pointer + declarator


def _render_type(
    request: _TypeRequest, named_types: dict[str, str] | None
) -> _Rendered | _Prototype | None:
    node, cv = _unwrap(request.node)
    if request.parameter:
        # The type of a by-value parameter erases its top-level cv.
        cv = ()
    return _render_indirections(node, cv, request.declarator, named_types)


def _render_indirections(
    node: dict[str, Any],
    cv: tuple[str, ...],
    declarator: str,
    named_types: dict[str, str] | None,
) -> _Rendered | _Prototype | None:
    prefix_pending = False
    while (kind := node.get("kind")) in _INDIRECTIONS:
        children = ast_inner(node)
        if len(children) != _POINTER_ARITY.get(kind, 1) or (kind in _REFERENCES and cv):
            return None
        if kind in _ARRAYS:
            suffix = _array_suffix(node)
            if suffix is None:
                return None
            if prefix_pending:
                declarator = f"({declarator})"
            declarator += suffix
            prefix_pending = False
            # C++ considers cv on an array typedef to qualify its elements.
            node, element_cv = _unwrap(children[0])
            cv = tuple(word for word in _QUALIFIERS if word in cv or word in element_cv)
        else:
            if kind == "MemberPointerType":
                prefix = _member_pointer_prefix(children[0], named_types)
                if prefix is None:
                    return None
            else:
                prefix = _PREFIXES[kind]
            declarator = _pointer_declarator(prefix, cv, declarator)
            prefix_pending = True
            node, cv = _unwrap(children[-1])
    if kind in _LEAVES and (spelling := _leaf_spelling(node, named_types)) is not None:
        return _Rendered(" ".join((*cv, spelling, declarator)).rstrip(), 0)
    if prefix_pending and kind == "FunctionProtoType" and not cv:
        return _prepare_prototype(node, declarator)
    return None


def _array_suffix(node: dict[str, Any]) -> str | None:
    if node["kind"] == "IncompleteArrayType":
        return "[]"
    size = node.get("size")
    if type(size) is int and size >= 0:
        return f"[{size}]"
    return None


def _member_pointer_prefix(
    owner: dict[str, Any], named_types: dict[str, str] | None
) -> str | None:
    record, qualifiers = _unwrap(owner)
    if record.get("kind") != "RecordType" or qualifiers:
        return None
    owner_type = _leaf_spelling(record, named_types)
    return f"{owner_type}::*" if owner_type is not None else None


def _prepare_prototype(proto: dict[str, Any], declarator: str) -> _Prototype | None:
    suffix = _prototype_suffix(proto)
    types = ast_inner(proto)
    if suffix is None or not types:
        return None

    convention = proto["cc"]
    if convention in _EXPLICIT_CONVENTIONS:
        declarator = f"__attribute__(({convention})) {declarator}"
    return _Prototype(
        declarator, suffix, types[1:], types[0], proto.get("variadic") is True
    )


def _render(
    node: dict[str, Any],
    named_types: dict[str, str] | None = None,
    *,
    parameter: bool = False,
) -> _Rendered | None:
    """Use a work stack to render parameters before the enclosing return type."""
    pending: list[_TypeRequest | _Prototype | _FinishPrototype] = [
        _TypeRequest(node, parameter=parameter)
    ]
    completed: list[_Rendered] = []
    while pending:
        task = pending.pop()
        if isinstance(task, _TypeRequest):
            part = _render_type(task, named_types)
            if part is None:
                return None
            if isinstance(part, _Rendered):
                completed.append(part)
            else:
                pending.append(part)
                pending.extend(
                    _TypeRequest(arg, parameter=True)
                    for arg in reversed(part.parameters)
                )
        elif isinstance(task, _Prototype):
            # Each parameter leaves one result, after any earlier siblings on the stack.
            start = len(completed) - len(task.parameters)
            arguments = completed[start:]
            del completed[start:]
            args = [argument.spelling for argument in arguments]
            if task.variadic:
                args.append("...")
            depth = max((argument.callable_depth for argument in arguments), default=0)
            declarator = f"({task.declarator})({', '.join(args)}){task.suffix}"
            pending.append(_FinishPrototype(depth))
            pending.append(_TypeRequest(task.result, declarator))
        else:
            result = completed.pop()
            completed.append(
                _Rendered(
                    result.spelling, 1 + max(task.argument_depth, result.callable_depth)
                )
            )
    return completed.pop()


def render_member_pointer_parameter(
    node: dict[str, Any], named_types: dict[str, str], *, by_value: bool = False
) -> str | None:
    """Render a supported member pointer with at most one outer indirection."""
    outer, cv = _unwrap(node)
    children = ast_inner(outer)
    value_kind = None
    ordinary_pointer = by_value and outer.get("kind") == "PointerType"
    if by_value:
        if ordinary_pointer:
            if len(children) != 1:
                return None
            outer, _ = _unwrap(children[0])
            children = ast_inner(outer)
        if outer.get("kind") != "MemberPointerType" or len(children) != 2:
            return None
        value, _ = _unwrap(children[-1])
        value_kind = value.get("kind")
        if value_kind == "PointerType":
            pointee = ast_inner(value)
            if len(pointee) != 1:
                return None
            value, _ = _unwrap(pointee[0])
            # A single pointer can select a callback field.
            callback_field = value.get("kind") == "FunctionProtoType"
            while value.get("kind") == "PointerType":
                pointee = ast_inner(value)
                if len(pointee) != 1:
                    return None
                value, _ = _unwrap(pointee[0])
            if value.get("kind") not in _LEAVES and not callback_field:
                return None
        elif value_kind not in _MEMBER_VALUE_TARGETS:
            return None
    elif (
        cv
        or outer.get("kind") not in _REFERENCES
        or len(children) != 1
        or _unwrap(children[0])[0].get("kind") != "MemberPointerType"
    ):
        return None
    rendered = _render(node, named_types, parameter=by_value)
    if (
        value_kind == "FunctionProtoType"
        and not ordinary_pointer
        and rendered is not None
        and rendered.callable_depth < 2
    ):
        return None  # Plain method pointers retain the existing alias evidence.
    return rendered.spelling if rendered is not None else None


def nested_callable_signature(
    alias: dict[str, Any],
    *,
    include_plain: bool = False,
    expected_pointer_kind: str | None = None,
) -> str | None:
    children = ast_inner(alias)
    if len(children) != 1:
        return None
    node, _ = _unwrap(children[0])
    kind = node.get("kind", "")
    if expected_pointer_kind is not None and kind != expected_pointer_kind:
        return None
    slots = ast_inner(node)
    if len(slots) != _POINTER_ARITY.get(kind):
        return None
    target, qualifiers = _unwrap(slots[-1])
    if target.get("kind") != "FunctionProtoType" or qualifiers:
        return None
    rendered = _render(children[0])
    minimum_depth = 1 if include_plain else 2
    if rendered is not None and rendered.callable_depth >= minimum_depth:
        return rendered.spelling
    return None


def member_callback_alias_type(alias: dict[str, Any]) -> dict[str, Any] | None:
    """Find the full type of an alias to a data member holding a callback."""
    children = ast_inner(alias)
    if len(children) != 1 or not isinstance(declaration := children[0], dict):
        return None
    outer, _ = _unwrap(declaration)
    member = ast_inner(outer)
    if outer.get("kind") != "MemberPointerType" or len(member) != 2:
        return None
    field, _ = _unwrap(member[-1])
    pointee = ast_inner(field)
    if field.get("kind") != "PointerType" or len(pointee) != 1:
        return None
    if _unwrap(pointee[0])[0].get("kind") != "FunctionProtoType":
        return None
    return declaration


def callable_type_names(root: dict[str, Any]) -> dict[str, str]:
    """Index stable, fully qualified nominal leaves by compiler ID."""
    return {
        identity: "::".join(path)
        for path, node in named_type_declarations(root, include_records=True)
        if node.get("kind") in {"RecordDecl", "CXXRecordDecl", "EnumDecl"}
        and isinstance(identity := node.get("id"), str)
    }


def render_member_callback_alias(
    node: dict[str, Any], named_types: dict[str, str]
) -> str | None:
    """Render an alias's target, preserving its outer cv qualification."""
    rendered = _render(node, named_types)
    return rendered.spelling if rendered is not None else None


def clang_nested_callable_alias_signatures(
    root: dict[str, Any], *, include_plain: bool
) -> dict[str, str]:
    """Resolve a stable signature only when the alias binds uniquely."""
    seen: set[str] = set()
    signatures: dict[str, str] = {}
    named_types = None
    for scope, alias in named_aliases(root):
        name = "::".join(scope)
        if name in seen:
            signatures.pop(name, None)
        else:
            if (member_callback := member_callback_alias_type(alias)) is not None:
                if named_types is None:
                    named_types = callable_type_names(root)
                signature = render_member_callback_alias(member_callback, named_types)
            else:
                signature = nested_callable_signature(
                    alias, include_plain=include_plain
                )
            if signature is not None:
                signatures[name] = signature
        seen.add(name)
    return signatures
