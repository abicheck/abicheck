# SPDX-License-Identifier: Apache-2.0
"""Compose a return declarator with a compiler-resolved pack-index type."""

from __future__ import annotations

import re
from typing import Literal, NamedTuple

from ...model.declarator_qualifiers import (
    _split_at_trailing_param_list,
    declarator_sigil_index,
)
from ...model.fundamental_type import is_fundamental_type_spelling

# Match the pointer's own group, leaving the method's trailing cv intact.
_CV = r"(?:const|volatile)"
_CALLABLE_POINTER_TAIL = re.compile(
    rf"\s*(?P<cv>{_CV}(?:\s+{_CV})*)?\s*(?P<bound>\[[0-9]+\])?(?=\)\s*\()"
)

ReturnIndirection = Literal["*", "&", "&&"]
AliasReturnModifier = ReturnIndirection | Literal["[]"] | int | tuple[str, ...]


class PackIndexReturn(NamedTuple):
    """Selected callable and its alias modifiers in inner-to-outer order."""

    spelling: str
    modifiers: tuple[AliasReturnModifier, ...]


def wrap_pack_index_return(
    target: str | PackIndexReturn | None,
    operator: str,
    qualifiers: tuple[str, ...] = (),
) -> str | None:
    """Compose alias modifiers and the enclosing return declarator."""
    if not target:
        return None
    modifiers: tuple[AliasReturnModifier, ...] = ()
    if isinstance(target, PackIndexReturn):
        target, modifiers = target
    # A single alias pointer also wraps a selected fundamental type.
    if modifiers == ("*",) and not (operator or qualifiers):
        operator = "*"
        modifiers = ()
    if not (operator or qualifiers or modifiers):
        return target
    if (
        not modifiers
        and not qualifiers
        and is_fundamental_type_spelling(target)
        and not any(char in target for char in "*&()[]")
    ):
        return f"{target} {operator}"
    # Find the first top-level group. A pointer inside a template argument
    # or parameter belongs to a different type.
    if split := _split_at_trailing_param_list(target):
        base, declarator = split
        sigil = declarator_sigil_index(declarator, 1)
        if (
            base
            and sigil is not None
            and declarator[sigil] == "*"
            and (pointer := _CALLABLE_POINTER_TAIL.match(declarator, sigil + 1))
        ):
            return _compose_callable(
                base + declarator[: sigil + 1],
                declarator[pointer.end() :],
                pointer["bound"] or "",
                set((pointer["cv"] or "").split()),
                (*modifiers, qualifiers, operator),
            )
    return None


def _compose_callable(
    prefix: str,
    suffix: str,
    bound: str,
    cv: set[str],
    modifiers: tuple[str | int | tuple[str, ...], ...],
) -> str | None:
    suffix = bound + suffix
    is_array = bool(bound)
    reference = ""
    for modifier in modifiers:
        if modifier in ("&", "&&"):
            # A reference applied to an alias collapses with any inner reference.
            reference = "&" if "&" in (reference, modifier) else "&&"
        elif isinstance(modifier, tuple):
            # Cv introduced through a reference alias does not qualify its referent.
            if not reference:
                cv.update(modifier)
        elif modifier == "":
            continue
        elif reference:
            return None
        elif isinstance(modifier, int) or modifier == "[]":
            if isinstance(modifier, int) and modifier <= 0:
                return None
            suffix = ("[]" if modifier == "[]" else f"[{modifier}]") + suffix
            is_array = True
        else:
            if cv:
                prefix += " ".join(q for q in ("const", "volatile") if q in cv) + " "
                cv.clear()
            # A pointer to an array binds inside the array suffix.
            if is_array:
                prefix += f"({modifier}"
                suffix = ")" + suffix
            else:
                prefix += modifier
            is_array = False
    qualifiers = " ".join(q for q in ("const", "volatile") if q in cv)
    if reference:
        if qualifiers:
            qualifiers += " "
        if is_array:
            reference = f"({reference})"
    return prefix + qualifiers + reference + suffix
