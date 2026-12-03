# SPDX-License-Identifier: Apache-2.0
"""Render the resolved pack-index leaf of supported signature declarators."""

from __future__ import annotations

from ....model.fundamental_type import is_fundamental_type_spelling
from .context import CastxmlParserContext

_RETURN_INDIRECTION = {
    "PointerType": "*",
    "ReferenceType": "&",
    "RValueReferenceType": "&&",
}


def _pack_target(ctx: CastxmlParserContext, type_id: str) -> str | None:
    """Follow elaborated qualifiers to the exact typedef and its joined leaf."""
    alias = ctx.resolve(type_id)
    if alias is not None and alias.tag == "ElaboratedType":
        alias = ctx.resolve(alias.get("type", ""))
    if alias is None or alias.tag != "Typedef":
        return None
    target_id = alias.get("type", "")
    target = ctx.resolve(target_id)
    if (
        target is not None
        and target.tag == "Unimplemented"
        and target.get("type_class") == "PackIndexing"
    ):
        return ctx.vector_spellings.get(target_id)
    return None


def _target(ctx: CastxmlParserContext, type_id: str) -> str | None:
    spelling = _pack_target(ctx, type_id)
    return spelling if is_fundamental_type_spelling(spelling) else None


def pack_index_parameter_type(ctx: CastxmlParserContext, type_id: str) -> str | None:
    if not ctx.vector_spellings:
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
    """Resolve a scalar wrapper or a confirmed callback return."""
    if not ctx.vector_spellings:
        return None
    node = ctx.resolve(type_id)
    operator = _RETURN_INDIRECTION.get(node.tag, "") if node is not None else ""
    if node is None or not operator:
        return _pack_target(ctx, type_id)
    type_id = node.get("type", "")
    if operator == "*" and (joined := ctx.pack_callback_returns.get(symbol)):
        # The sidecar preserves the callback's exception specification.
        # Confirm that the XML return actually contains a pack-index slot.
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
            return joined
    target = _target(ctx, type_id)
    if target and not any(char in target for char in "*&()[]"):
        return f"{target} {operator}"
    return None
