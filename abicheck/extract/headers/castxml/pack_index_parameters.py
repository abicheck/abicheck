# SPDX-License-Identifier: Apache-2.0
"""Render the resolved pack-index leaf of supported signature declarators."""

from __future__ import annotations

from xml.etree.ElementTree import Element

from ....model.fundamental_type import is_fundamental_type_spelling
from ....model.int_spelling import canonical_int_spelling
from ..pack_index_returns import (
    AliasReturnModifier,
    PackIndexReturn,
    ReturnIndirection,
    wrap_pack_index_return,
)
from .context import CastxmlParserContext
from .type_resolution import pack_selected_type_name, type_name
from .vector_spellings import is_pack_index_node

_RETURN_INDIRECTION: dict[str, ReturnIndirection] = {
    "PointerType": "*",
    "ReferenceType": "&",
    "RValueReferenceType": "&&",
}
_ALIAS_MODIFIERS = {"CvQualifiedType", "ArrayType"} | _RETURN_INDIRECTION.keys()


def _return_alias_modifier(modifier: Element) -> AliasReturnModifier | None:
    if indirection := _RETURN_INDIRECTION.get(modifier.tag):
        return indirection
    if modifier.tag == "ArrayType":
        last = modifier.get("max")
        if modifier.get("min") != "0" or last is None:
            return None
        if last == "":
            return "[]"
        if last.isdecimal() and len(last) <= 20:
            return int(last) + 1
        return None
    if modifier.get("restrict") == "1":
        return None
    qualifiers = tuple(q for q in ("const", "volatile") if modifier.get(q) == "1")
    return qualifiers or None


def _pack_target(
    ctx: CastxmlParserContext, type_id: str, *, follow_chain: bool = False
) -> PackIndexReturn | None:
    """Find the joined pack leaf and the alias modifiers used by a return."""
    alias = ctx.resolve(type_id)
    if alias is not None and alias.tag == "ElaboratedType":
        alias = ctx.resolve(alias.get("type", ""))
    if alias is None:
        return None
    if alias.tag == "PackIndexingType":
        target_id = alias.get("id", type_id)
    elif alias.tag == "Typedef":
        target_id = alias.get("type", "")
    else:
        return None
    target = ctx.resolve(target_id)
    modifiers: list[AliasReturnModifier] = []
    if follow_chain:
        seen = {type_id}
        while target is not None:
            if target.tag in _ALIAS_MODIFIERS:
                modifier = _return_alias_modifier(target)
                if modifier is None:
                    return None
                modifiers.append(modifier)
            elif target.tag not in {"Typedef", "ElaboratedType"}:
                break
            if target_id in seen:
                return None
            seen.add(target_id)
            target_id = target.get("type", "")
            target = ctx.resolve(target_id)
    if target is not None and is_pack_index_node(target):
        selected = target.get("type") if target.tag == "PackIndexingType" else None
        spelling = (
            pack_selected_type_name(ctx, selected)
            if selected
            else ctx.vector_spellings.get(target_id)
        )
        if spelling is not None:
            return PackIndexReturn(spelling, tuple(reversed(modifiers)))
    return None


def _target(ctx: CastxmlParserContext, type_id: str) -> str | None:
    target = _pack_target(ctx, type_id)
    spelling = target.spelling if target is not None else None
    return spelling if is_fundamental_type_spelling(spelling) else None


def pack_index_parameter_type(ctx: CastxmlParserContext, type_id: str) -> str | None:
    if not ctx.has_pack_index_types:
        return None
    if direct := _target(ctx, type_id):
        return direct
    outer = ctx.resolve(type_id)
    if outer is None:
        return None
    nested_id = outer.get("type", "")
    nested = ctx.resolve(nested_id)
    if nested is None:
        return None
    if outer.tag == "ReferenceType" and nested.tag == "ArrayType":
        bound = nested.get("max", "")
        if nested.get("min") == "0" and bound.isdecimal():
            if target := _target(ctx, nested.get("type", "")):
                return f"{target} (&)[{int(bound) + 1}]"
    if outer.tag != "PointerType":
        return None
    if target := _target(ctx, nested_id):
        return f"{target} *"
    if nested.tag != "FunctionType" or len(nested) != 1 or nested[0].tag != "Argument":
        return None
    if nested.get("attributes") or ctx.function_type_cc.get(nested_id):
        return None
    ret = ctx.resolve(nested.get("returns", ""))
    if ret is None or ret.tag != "FundamentalType" or ret.get("name") != "void":
        return None
    if target := _target(ctx, nested[0].get("type", "")):
        return f"void (*)({target})"
    return None


def pack_index_return_type(
    ctx: CastxmlParserContext, type_id: str, *, symbol: str = ""
) -> str | None:
    """Resolve a pack-selected return or a callback with a pack-indexed slot."""
    if not ctx.has_pack_index_types:
        return None
    node = ctx.resolve(type_id)
    if node is None:
        return None
    operator = _RETURN_INDIRECTION.get(node.tag, "")
    if operator:
        type_id = node.get("type", "")
    if operator == "*":
        callback = ctx.resolve(type_id)
        if (
            callback is not None
            and callback.tag == "FunctionType"
            and len(callback) == 1
            and callback[0].tag == "Argument"
            and (
                _target(ctx, callback.get("returns", ""))
                or _target(ctx, callback[0].get("type", ""))
            )
        ):
            if native := _native_pack_callback(ctx, callback):
                return native
            if joined := ctx.pack_callback_returns.get(symbol):
                return joined
    qualifiers: tuple[str, ...] = ()
    qualified = ctx.resolve(type_id)
    if qualified is not None and qualified.tag == "CvQualifiedType":
        if qualified.get("restrict") == "1":
            return None
        qualifiers = tuple(q for q in ("const", "volatile") if qualified.get(q) == "1")
        if not qualifiers:
            return None
        type_id = qualified.get("type", "")
    return wrap_pack_index_return(
        _pack_target(ctx, type_id, follow_chain=True), operator, qualifiers
    )


def _native_pack_callback(ctx: CastxmlParserContext, callback: Element) -> str | None:
    # Native FunctionType records its convention and noexcept independently
    # from the enclosing function. The legacy XML needs the sidecar.
    qualifier = callback.get("noexcept")
    if (
        not ctx.native_pack_index_types
        or callback.get("calling_convention") != "cdecl"
        or callback.get("attributes")
        or qualifier not in (None, "1")
    ):
        return None
    result_id = callback.get("returns", "")
    parameter_id = callback[0].get("adjusted_type") or callback[0].get("type") or ""
    result_pack, parameter_pack = _target(ctx, result_id), _target(ctx, parameter_id)
    if not (result_pack or parameter_pack):
        return None
    result = result_pack or type_name(ctx, result_id)
    parameter = parameter_pack or type_name(ctx, parameter_id)
    if not all(is_fundamental_type_spelling(slot) for slot in (result, parameter)):
        return None
    suffix = " noexcept" if qualifier == "1" else ""
    return f"{canonical_int_spelling(result)} (*)({canonical_int_spelling(parameter)}){suffix}"
