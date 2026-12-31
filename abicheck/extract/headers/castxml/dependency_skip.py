# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Which castxml functions the parse builds when dependency scoping will run.

A C++ header reaches the whole standard library: on SVS castxml listed 309,853
functions, 255,352 of them in toolchain headers, and dependency scoping dropped
each one after the snapshot and its graph were built. Under
:func:`~abicheck.extract.dependency_exclusion.dependency_exclusion_scope` they
are recorded here by header and linker name and never built.
"""

from __future__ import annotations

from collections.abc import Callable
from xml.etree.ElementTree import Element

from ...declaration_provenance import header_from_location
from ...dependency_exclusion import active_dependency_predicate
from .context import CastxmlParserContext
from .location import in_private_class, is_builtin_element, source_location

__all__ = ["is_compiler_declared", "retained_function_elements"]


def is_compiler_declared(ctx: CastxmlParserContext, el: Element) -> bool:
    """Whether the compiler, not a header's author, declared this function.

    A built-in or a command-line synthetic declaration; a namespace-scope
    function clang declares itself: a library builtin (``__builtin_memcpy``)
    where an implicit copy of an array member uses it, located at that record
    in the user's header. No user wrote it and no library owes an export for it.
    Nor is a member the compiler made for a private nested class: no caller
    can name that class, and the member would read as public API.
    """
    return is_builtin_element(ctx, el) or (
        el.get("artificial") == "1"
        and (el.tag == "Function" or in_private_class(ctx, el))
    )


def retained_function_elements(
    ctx: CastxmlParserContext,
    display_name: Callable[[CastxmlParserContext, Element], str],
) -> list[Element]:
    """The function elements to build; the rest go to ``ctx.skipped_functions``."""
    is_dependency = active_dependency_predicate()
    if is_dependency is None:
        return ctx.function_els
    retained: list[Element] = []
    skipped = ctx.skipped_functions = {}
    for el in ctx.function_els:
        header = header_from_location(source_location(ctx, el))
        if header is None or not is_dependency(header):
            retained.append(el)
            continue
        names = skipped.setdefault(header, {})
        symbol = el.get("mangled", "")
        name = display_name(ctx, el)
        # castxml may give a constructor no linker name; its class name is none.
        if not symbol and el.tag not in ("Constructor", "Destructor"):
            symbol = name
        if symbol and name and not is_compiler_declared(ctx, el):
            names[symbol] = name
    return retained
