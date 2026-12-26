# SPDX-License-Identifier: Apache-2.0
"""Write a standard type-trait shorthand as the member it names.

[meta.type.synop] defines ``enable_if_t<B, T>`` as ``typename enable_if<B,
T>::type`` and ``is_same_v<T, U>`` as ``is_same<T, U>::value``. A header that
moves from one spelling to the other declares the same type.
"""

from __future__ import annotations

import re

_TRANSFORMATIONS = (
    "add_const|add_cv|add_lvalue_reference|add_pointer|add_rvalue_reference"
    "|add_volatile|aligned_storage|aligned_union|common_reference|common_type"
    "|conditional|decay|enable_if|invoke_result|make_signed|make_unsigned"
    "|remove_all_extents|remove_const|remove_cv|remove_cvref|remove_extent"
    "|remove_pointer|remove_reference|remove_volatile|result_of|tuple_element"
    "|type_identity|underlying_type|unwrap_ref_decay|unwrap_reference"
)
_PREDICATES = (
    r"is_\w+|has_\w+|alignment_of|conjunction|disjunction|extent|negation|rank"
    "|tuple_size"
)
_SHORTHAND = re.compile(
    rf"\bstd::(?:(?P<type>{_TRANSFORMATIONS})_t|(?P<value>{_PREDICATES})_v)(?=<)"
)

_MEMBER = re.compile(r"::(?:value|type)\b")
_TRAIT = re.compile(rf"(?<![\w:])std::(?:{_TRANSFORMATIONS}|{_PREDICATES})(?=<)")


def expand_trait_aliases(spelling: str) -> str:
    """*spelling* with every ``std::X_t<...>`` and ``std::X_v<...>`` expanded.

    An argument list that does not close (a ``>`` operator inside it) leaves
    the rest of the text as written.
    """
    if "_t<" not in spelling and "_v<" not in spelling:
        return spelling
    start = 0
    while (match := _SHORTHAND.search(spelling, start)) is not None:
        end = _closing(spelling, match.end())
        if end is None:
            return spelling
        trait = match["type"] or match["value"]
        prefix = spelling[: match.start()]
        member = "value"
        if match["type"]:
            member = "type"
            prefix += "" if prefix.endswith("typename ") else "typename "
        # Resume inside the arguments: they can hold more shorthands.
        head = f"{prefix}std::{trait}"
        spelling = f"{head}{spelling[match.end() : end]}::{member}{spelling[end:]}"
        start = len(head)
    return spelling


def without_trait_namespace(spelling: str) -> str:
    """*spelling* with ``std::`` left out before a trait whose member it names:
    Clang prints ``is_same<T, U>::value`` in the arguments it resolved. Any
    other ``std::`` tells two entities apart and stays."""
    out, start = [], 0
    for match in _TRAIT.finditer(spelling):
        end = _closing(spelling, match.end())
        if end is not None and _MEMBER.match(spelling, end):
            out.append(spelling[start : match.start()])
            start = match.start() + len("std::")
    return "".join((*out, spelling[start:]))


def _closing(text: str, start: int) -> int | None:
    depth = parentheses = 0
    for index in range(start, len(text)):
        char = text[index]
        if char in "([{":
            parentheses += 1
        elif char in ")]}":
            parentheses -= 1
        elif parentheses == 0 and char in "<>":
            depth += 1 if char == "<" else -1
            if depth == 0:
                return index + 1
    return None
