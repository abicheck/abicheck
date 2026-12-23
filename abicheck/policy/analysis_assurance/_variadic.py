# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public C ellipses.

A prototype exposes the fixed arguments and the ellipsis. The sequence
selected by a tag or format string is a client protocol. Neither the presence
of DWARF nor a difference in instruction bytes proves a change to it.
"""

from __future__ import annotations

from ...model.snapshot import AbiSnapshot
from ...model.surface_facts import is_header_declared, is_public_export
from ._unobserved_finding import UnobservedFinding

VARIADIC_DIMENSION = "C variadic argument protocols"


def _exports(snapshot: AbiSnapshot) -> set[str]:
    if not snapshot.from_headers or snapshot.elf is None:
        return set()
    return {
        f.mangled
        for f in snapshot.declarations.functions
        if f.is_variadic_fact is not None
        and f.is_variadic_fact.is_present
        and f.is_variadic_fact.value is True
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
            f"export(s) ({sample}). The ellipsis does not specify the types or "
            "order of unnamed arguments. Test old callers for each supported "
            "format or selector.",
            lowers_status=False,
        )
    ]
