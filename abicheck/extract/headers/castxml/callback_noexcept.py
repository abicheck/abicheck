# SPDX-License-Identifier: Apache-2.0
"""Join exception specifications for direct function-pointer parameters."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from ....model.callback_noexcept import direct_callback_exception_spec
from ....model.name_decoration.macho_underscore import strip_darwin_itanium_decoration
from ..clang.ast_inner import ast_inner
from ..clang.context import has_explicit_asm_label
from .vector_spellings import _castxml_function_key, _castxml_scope

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


ParameterKey = tuple[str, str, int]


def _clang_parameters(
    root: dict[str, Any],
    keys: set[ParameterKey],
    target_triple: str | None,
    scope: tuple[str, ...] = (),
) -> Iterator[tuple[ParameterKey, bool | None]]:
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
            owner = "::".join(scope)
            key = f"{owner}::{name}" if mangled == name and owner else mangled
            params = (p for p in ast_inner(node) if p.get("kind") == "ParmVarDecl")
            for i, param in enumerate(params):
                slot = owner, key, i
                if slot not in keys:
                    continue
                spec = direct_callback_exception_spec(
                    param.get("type", {}).get("qualType", "")
                )
                yield slot, spec[1] if spec is not None else None
        elif kind in {"NamespaceDecl", "LinkageSpecDecl", "ExternCContextDecl"}:
            yield from _clang_parameters(
                node, keys, target_triple, (*scope, name) if name else scope
            )


def _callback_parameters(
    root: Element, local_ids: set[str | None]
) -> Iterator[tuple[str, ParameterKey]]:
    index = {node.get("id", ""): node for node in root.iter()}
    for fn in root.iter("Function"):
        if fn.get("file") not in local_ids:
            continue
        for i, argument in enumerate(fn.iterfind("Argument")):
            pointer = index.get(argument.get("type", ""))
            if pointer is not None and pointer.tag == "CvQualifiedType":
                pointer = index.get(pointer.get("type", ""))
            if pointer is None or pointer.tag != "PointerType":
                continue
            target = index.get(pointer.get("type", ""))
            if target is not None and target.tag == "FunctionType":
                yield (
                    f"{fn.get('id')}:{i}",
                    (_castxml_scope(fn, index), _castxml_function_key(fn, index), i),
                )


def has_callback_parameters(root: Element, local_ids: set[str | None]) -> bool:
    return (
        root.find("FunctionType") is not None
        and next(_callback_parameters(root, local_ids), None) is not None
    )


def resolve_callback_noexcept(
    root: Element,
    clang_root: dict[str, Any],
    local_ids: set[str | None],
    target_triple: str | None,
) -> dict[str, bool]:
    """Read the specifier for each matching CastXML declaration and slot."""
    slots = list(_callback_parameters(root, local_ids))
    by_parameter: dict[ParameterKey, set[bool | None]] = {}
    for key, observed in _clang_parameters(
        clang_root, {key for _, key in slots}, target_triple
    ):
        by_parameter.setdefault(key, set()).add(observed)
    joined: dict[str, bool] = {}
    for slot, key in slots:
        values = by_parameter.get(key)
        if values in ({False}, {True}):
            joined[slot] = values == {True}
    return joined
