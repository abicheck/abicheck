# SPDX-License-Identifier: Apache-2.0
"""Function types CastXML leaves out because a macro wrote their attribute.

``#define CB __attribute__((ms_abi))`` and ``typedef CB int (*cb_t)(int);``
give ``<Unimplemented type_class="MacroQualified"/>``: neither the result, the
parameters nor the convention survive. Clang's text of the declaration states
them, so the join keeps the function type under its pointer, as
``CB int (int) __attribute__((ms_abi))``, and the declarator goes back in
where CastXML's own graph has it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from xml.etree.ElementTree import Element

__all__ = ["MACRO_FUNCTION", "function_under_declarator", "with_declarator"]

#: CastXML's ``type_class`` for such a node.
MACRO_FUNCTION = "MacroQualified"

#: ``CB int (*)(int)``, or ``CB int ((*[2]))(int)`` as newer releases print it.
_DECLARED = re.compile(
    r"(?P<macro>[A-Za-z_]\w*) (?P<result>[^()]+?) ?"
    r"(?:\((?:\s|[*&()\[\]\d]|const\b|volatile\b)*[*&](?:\s|[*&()\[\]\d]|const\b|volatile\b)*\))?"
    r"(?P<rest>\(.*)"
)
_FUNCTION = re.compile(r"(?P<head>[^()]*[^() ]) (?P<rest>\(.*)")


def function_under_declarator(
    qual_type: str, conventions: Mapping[str, str] | None = None
) -> str | None:
    """The function type *qual_type* declares through a macro attribute.

    The macro's name is dropped when Clang also prints the attribute it stands
    for, and replaced by the attribute when *conventions*
    (:mod:`..convention_macros`) defines it; otherwise it is all that is known
    of the attribute and stays."""
    found = _DECLARED.fullmatch(" ".join(qual_type.split()))
    if found is None:
        return None
    text = f"{found['result']} {found['rest']}"
    if "__attribute__" in found["rest"].rpartition(")")[0]:
        return text
    convention = (conventions or {}).get(found["macro"])
    if convention is not None:
        return f"{text} __attribute__(({convention}))" if convention else text
    return f"{found['macro']} {text}"


def with_declarator(
    joined: Mapping[str, str], node: Element, declarator: str
) -> str | None:
    """The function *node* stands for, with *declarator* (``*``) where C writes it."""
    if node.get("type_class") != MACRO_FUNCTION:
        return None
    found = _FUNCTION.fullmatch(joined.get(node.get("id", ""), ""))
    if found is None or not declarator:
        return None
    return f"{found['head']} ({declarator}){found['rest']}"
