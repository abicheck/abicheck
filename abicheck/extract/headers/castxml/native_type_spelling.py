# SPDX-License-Identifier: Apache-2.0
"""Canonical spellings of newer native CastXML type nodes."""

from collections.abc import Callable
from xml.etree.ElementTree import Element

from ....model.int_spelling import canonical_int_spelling
from .context import CastxmlParserContext


def native_type_spelling(
    ctx: CastxmlParserContext, el: Element, resolve_spelling: Callable[[str], str]
) -> str:
    tag = el.tag
    if tag == "BitIntType":
        precision = el.get("precision", "")
        signed = el.get("signed")
        if (
            precision.isdecimal()
            and len(precision) <= 10
            and int(precision)
            and signed in {"0", "1"}
        ):
            return f"{'unsigned ' if signed == '0' else ''}_BitInt({precision})"
    elif tag == "PackIndexingType":
        if target := el.get("type"):
            return resolve_spelling(target)
        return ctx.vector_spellings.get(el.get("id", ""), "Unimplemented")
    else:
        target_id = el.get("type", "")
        element = ctx.resolve(target_id)
        if element is not None:
            spelling = canonical_int_spelling(resolve_spelling(target_id))
            if tag == "ComplexType":
                return f"_Complex {spelling}"
            lanes = el.get("count", "")
            bits = element.get("size", "")
            if all(
                value.isdecimal() and len(value) <= 10 and int(value)
                for value in (lanes, bits)
            ):
                width = int(bits) * int(lanes)
                if width % 8 == 0:
                    return f"{spelling} __attribute__((vector_size({width // 8})))"
    return "Unimplemented"
