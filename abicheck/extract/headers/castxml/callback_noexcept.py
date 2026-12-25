# SPDX-License-Identifier: Apache-2.0
"""Join callable qualifications and exact member-pointer parameter types."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from ....model.callback_noexcept import (
    MEMBER_POINTER_REFERENCE_EVIDENCE,
    MEMBER_POINTER_SUFFIXES,
    MEMBER_POINTER_VALUE_EVIDENCE,
    CallableQualifier,
    direct_callback_exception_spec,
    direct_member_pointer_qualifiers,
    member_pointer_reference_evidence,
    member_pointer_value_evidence,
)
from ....model.name_decoration.macho_underscore import strip_darwin_itanium_decoration
from ..clang.ast_inner import ast_inner
from ..clang.callable_alias import callable_alias_target
from ..clang.context import has_explicit_asm_label
from ..clang.member_pointer_references import MemberPointerReferences
from ..scope_segments import castxml_scope
from .vector_spellings import _castxml_function_key, _castxml_scope

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


ParameterKey = tuple[str, str, int]


def _clang_parameters(
    root: dict[str, Any],
    keys: dict[ParameterKey, str],
    target_triple: str | None,
    references: MemberPointerReferences | None,
    scope: tuple[str, ...] = (),
    xml_scope: tuple[str, ...] = (),
) -> Iterator[tuple[ParameterKey, CallableQualifier | None]]:
    """*scope* names every namespace; *xml_scope* omits the inline ones, as the
    context CastXML gives a function does."""
    for node in ast_inner(root):
        if not isinstance(node, dict):
            continue
        kind, name = node.get("kind"), node.get("name") or ""
        if kind == "FunctionDecl":
            mangled = node.get("mangledName")
            if not isinstance(mangled, str) or not mangled:
                continue
            mangled = strip_darwin_itanium_decoration(
                mangled,
                mangled,
                target_triple,
                name=name,
                is_extern_c=mangled == f"_{name}",
                has_asm_label=has_explicit_asm_label(node),
            )
            owner = "::".join(xml_scope)
            key = f"{owner}::{name}" if mangled == name and owner else mangled
            params = (p for p in ast_inner(node) if p.get("kind") == "ParmVarDecl")
            for i, param in enumerate(params):
                slot = owner, key, i
                kind = keys.get(slot)
                if kind is not None:
                    info = param.get("type", {})
                    if kind == "MemberPointerReference":
                        reference = (
                            references.resolve(param, node, scope)
                            if references
                            else None
                        )
                        yield (
                            slot,
                            MEMBER_POINTER_REFERENCE_EVIDENCE + reference
                            if reference
                            else None,
                        )
                        continue
                    if kind == "Typedef":
                        yield slot, callable_alias_target(param)
                        continue
                    spelling = info.get("qualType", "")
                    if kind in {
                        "DataMemberPointer",
                        "IndirectMemberPointer",
                        "MethodType",
                        "MethodAlias",
                    }:
                        if (
                            kind == "MethodType"
                            and (
                                qualifiers := direct_member_pointer_qualifiers(spelling)
                            )
                            is not None
                        ):
                            yield slot, qualifiers[1]
                            continue
                        member = (
                            references.resolve(param, node, scope, by_value=True)
                            if references
                            else None
                        )
                        yield (
                            slot,
                            MEMBER_POINTER_VALUE_EVIDENCE + member
                            if member is not None
                            else callable_alias_target(param)
                            if kind == "MethodAlias"
                            else None,
                        )
                        continue
                    spec = direct_callback_exception_spec(spelling)
                    yield slot, spec[1] if spec is not None else None
        elif kind in {"NamespaceDecl", "LinkageSpecDecl", "ExternCContextDecl"}:
            yield from _clang_parameters(
                node,
                keys,
                target_triple,
                references,
                (*scope, name) if name else scope,
                castxml_scope(xml_scope, node) if name else xml_scope,
            )


def _is_member_pointer(target: Element, index: dict[str, Element]) -> bool:
    for _ in range(12):
        if target.tag == "OffsetType":
            return True
        child = index.get(target.get("type", ""))
        if child is None:
            return False
        if target.tag == "PointerType":
            return child.tag == "MethodType"
        if target.tag not in {"CvQualifiedType", "Typedef", "ElaboratedType"}:
            return False
        target = child
    return False


def _callback_parameters(
    root: Element, local_ids: set[str | None], include_functions: bool
) -> Iterator[tuple[str, ParameterKey, str]]:
    index = {node.get("id", ""): node for node in root.iter()}
    for fn in root.iter("Function"):
        if fn.get("file") not in local_ids:
            continue
        for i, argument in enumerate(fn.iterfind("Argument")):
            pointer = index.get(argument.get("type", ""))
            aliased = False
            reference = False
            for _ in range(12):
                if pointer is None:
                    break
                if pointer.tag in {"ReferenceType", "RValueReferenceType"}:
                    if reference:
                        break
                    reference = True
                elif pointer.tag not in {
                    "CvQualifiedType",
                    "Typedef",
                    "ElaboratedType",
                }:
                    break
                aliased |= pointer.tag == "Typedef"
                pointer = index.get(pointer.get("type", ""))
            if pointer is None:
                continue
            target = (
                index.get(pointer.get("type", ""))
                if pointer.tag == "PointerType"
                else None
            )
            kind = None
            if reference:
                if pointer.tag == "OffsetType" or (
                    target is not None and target.tag == "MethodType"
                ):
                    kind = "MemberPointerReference"
            elif pointer.tag == "OffsetType":
                kind = "DataMemberPointer"
            elif target is not None:
                if target.tag == "MethodType":
                    kind = "MethodAlias" if aliased else target.tag
                elif include_functions and target.tag == "FunctionType":
                    kind = "Typedef" if aliased else target.tag
                elif _is_member_pointer(target, index):
                    kind = "IndirectMemberPointer"
            if kind is not None:
                yield (
                    f"{fn.get('id')}:{i}",
                    (_castxml_scope(fn, index), _castxml_function_key(fn, index), i),
                    kind,
                )


def has_callback_parameters(
    root: Element, local_ids: set[str | None], include_functions: bool
) -> bool:
    return (
        root.find("MethodType") is not None
        or root.find("OffsetType") is not None
        or include_functions
        and root.find("FunctionType") is not None
    ) and next(
        _callback_parameters(root, local_ids, include_functions), None
    ) is not None


def resolve_callback_noexcept(
    root: Element,
    clang_root: dict[str, Any],
    local_ids: set[str | None],
    target_triple: str | None,
    *,
    include_functions: bool = True,
) -> dict[str, CallableQualifier]:
    """Read the specifier for each matching CastXML declaration and slot."""
    slots = list(_callback_parameters(root, local_ids, include_functions))
    references = (
        MemberPointerReferences(clang_root)
        if any(
            kind
            in {
                "DataMemberPointer",
                "IndirectMemberPointer",
                "MemberPointerReference",
                "MethodType",
                "MethodAlias",
            }
            for _, _, kind in slots
        )
        else None
    )
    by_parameter: dict[ParameterKey, set[CallableQualifier | None]] = {}
    for key, observed in _clang_parameters(
        clang_root, {key: kind for _, key, kind in slots}, target_triple, references
    ):
        by_parameter.setdefault(key, set()).add(observed)
    joined: dict[str, CallableQualifier] = {}
    for slot, key, _ in slots:
        values = by_parameter.get(key, set())
        if len(values) == 1:
            value = next(iter(values))
            if value is not None:
                joined[slot] = value
    return joined


def callback_parameter_evidence(
    value: CallableQualifier | None,
) -> tuple[str, bool, str | None, str | None, str | None]:
    if value is None:
        return "", False, None, None, None
    if isinstance(value, bool):
        return (" noexcept" if value else ""), True, None, None, None
    if value in MEMBER_POINTER_SUFFIXES:
        return value, True, None, None, None
    if (reference := member_pointer_reference_evidence(value)) is not None:
        return "", False, None, reference, None
    if (member_value := member_pointer_value_evidence(value)) is not None:
        return "", False, None, None, member_value
    return "", False, value, None, None
