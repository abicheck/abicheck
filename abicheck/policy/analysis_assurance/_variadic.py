# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public C ellipses and ``va_list`` parameters.

A prototype exposes the fixed arguments and the ellipsis. The sequence
selected by a tag or format string is a client protocol. Neither the presence
of DWARF nor a difference in instruction bytes proves a change to it. A
``va_list`` parameter (``vprintf``) carries the same undeclared sequence.
"""

from __future__ import annotations

from ...model.declarations import Function
from ...model.snapshot import AbiSnapshot
from ...model.surface_facts import is_header_declared, is_public_export
from ._unobserved_finding import UnobservedFinding

VARIADIC_DIMENSION = "C variadic argument protocols"


def _takes_unnamed_arguments(f: Function) -> bool:
    facts = (f.is_variadic_fact, *(p.is_va_list_fact for p in f.params))
    return any(
        fact is not None and fact.is_present and fact.value is True for fact in facts
    )


def _exports(snapshot: AbiSnapshot) -> set[str]:
    if not snapshot.from_headers or snapshot.elf is None:
        return set()
    return {
        f.mangled
        for f in snapshot.declarations.functions
        if _takes_unnamed_arguments(f)
        and f.is_extern_c
        and f.mangled
        and is_header_declared(f)
        and is_public_export(f)
    }


def variadic_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    """One informational note about retained exports, never a change claim."""
    if old is None or not (before := _exports(old)):
        return []
    common = before & _exports(new)
    if not common:
        return []
    sample = ", ".join(ascii(name[:100]) for name in sorted(common)[:3])
    return [
        UnobservedFinding(
            VARIADIC_DIMENSION,
            "new",
            f"C variadic argument protocols unverified for {len(common)} shared "
            f"export(s) ({sample}). Neither an ellipsis nor a va_list specifies "
            "the types or order of unnamed arguments. Test old callers for each supported "
            "format or selector.",
            lowers_status=False,
        )
    ]
