# SPDX-License-Identifier: Apache-2.0
"""The origin of each typedef, from the headers that declare it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..model.declaration_headers import declaring_header_set, has_attribution
from ..model.vocabulary import NON_PUBLIC_ORIGINS, ScopeOrigin


def origins_by_typedef(
    decls: Any, classify: Callable[[str | None], ScopeOrigin]
) -> dict[str, ScopeOrigin] | None:
    """Each typedef key's origin from its producer-recorded declaring headers
    (``model.declaration_headers``), or ``None`` when neither typedef map
    carries attribution (a DWARF producer, a loaded snapshot): unknown, never
    private. A key seen in several headers is public when any of them is,
    unknown when any is unknown/unrecorded, and non-public only when all are."""
    maps = (decls.typedefs, decls.typedefs_qualified)
    if not any(has_attribution(m) for m in maps):
        return None
    # One observation set per key across *both* maps: a key's spelling in
    # one map can be attributed while the other's is not, and the verdict
    # must weigh every observation, not whichever map is read last.
    seen: dict[str, set[ScopeOrigin]] = {}
    for mapping in maps:
        for key in mapping:
            found = {classify(h) for h in declaring_header_set(mapping, key)}
            # No recorded declaring header is an unknown observation.
            seen.setdefault(key, set()).update(found or {ScopeOrigin.UNKNOWN})
    out: dict[str, ScopeOrigin] = {}
    for key, found in seen.items():
        if ScopeOrigin.PUBLIC_HEADER in found:
            out[key] = ScopeOrigin.PUBLIC_HEADER
        elif found <= NON_PUBLIC_ORIGINS:
            out[key] = (
                ScopeOrigin.PRIVATE_HEADER
                if ScopeOrigin.PRIVATE_HEADER in found
                else min(found)
            )
    return out
