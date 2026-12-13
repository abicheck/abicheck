# SPDX-License-Identifier: Apache-2.0
"""Surface-scope confidence notes that mean a finding may be hidden or
mis-scoped on missing evidence (ADR-024 §D5.3), and the human-readable
``coverage_warnings`` each one adds, so every report format states the gap,
not only the structured ``surface_scope`` block.
"""

from __future__ import annotations

from collections.abc import Iterable

from .inline_reach_exports import INLINE_REACH_NOT_COLLECTED, INLINE_REACH_PARTIAL

__all__ = ["SCOPE_NOTE_HEADER_ORIGIN_UNKNOWN", "scope_note_coverage_warnings"]

# A finding was demoted through a type whose header origin was not read
# (``PublicSurface.header_origin_unknown_types``): the demotion rests on
# missing evidence, not on a confirmed non-public origin.
SCOPE_NOTE_HEADER_ORIGIN_UNKNOWN = "header-origin-unknown"

_WARNINGS = {
    SCOPE_NOTE_HEADER_ORIGIN_UNKNOWN: (
        "public-surface scoping demoted finding(s) through type(s) whose "
        "header origin was not collected (header-origin-unknown): those "
        "findings are listed out-of-surface, but whether the types are "
        "public could not be established"
    ),
    INLINE_REACH_NOT_COLLECTED: (
        "which exports public inline and template bodies reach was not "
        "collected (inline-reach-not-collected; the castxml frontend sees no "
        "function bodies): exported internal-namespace entities and template "
        "instantiations those bodies call stay outside the public contract, "
        "so a break in one may be under-reported; the clang frontend "
        "(--set compile.frontend=clang) collects this evidence"
    ),
    INLINE_REACH_PARTIAL: (
        "some references in public inline and template bodies could not be "
        "resolved (inline-reach-partial): an export reached only through "
        "them stays outside the public contract"
    ),
}


def scope_note_coverage_warnings(notes: Iterable[str]) -> list[str]:
    """The ``coverage_warnings`` text for each warning-worthy note."""
    return [_WARNINGS[note] for note in notes if note in _WARNINGS]
