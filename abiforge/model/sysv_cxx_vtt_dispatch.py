# SPDX-License-Identifier: Apache-2.0
"""Same-size Itanium VTT retargeting and ordinary relink controls."""

from __future__ import annotations

from typing import Literal

Variant = Literal[
    "old", "vtt-entry", "relink", "bsymbolic", "relr", "vtt-entry-bsymbolic"
]
Kind = Literal["unchanged", "forward", "reverse"]

NAMED_WITNESS = "cxx-named-vtt-construction-dispatch"
STRIPPED_WITNESS = "cxx-stripped-vtt-construction-dispatch"
EDITS: tuple[tuple[Variant, Variant], ...] = (
    ("old", "old"),
    ("old", "vtt-entry"),
    ("vtt-entry", "old"),
    ("vtt-entry", "vtt-entry"),
    ("old", "relink"),
    ("old", "bsymbolic"),
    ("old", "relr"),
    ("vtt-entry", "vtt-entry-bsymbolic"),
    ("old", "vtt-entry-bsymbolic"),
    ("vtt-entry-bsymbolic", "old"),
    ("relink", "vtt-entry"),
    ("vtt-entry", "relr"),
)


def construction(variant: Variant) -> int:
    return 10 if variant in {"vtt-entry", "vtt-entry-bsymbolic"} else 20


def diagnostic_class(old: Variant, new: Variant) -> Kind:
    before, after = construction(old), construction(new)
    if before == after:
        return "unchanged"
    return "forward" if before == 20 else "reverse"


def name(old: Variant, new: Variant) -> str:
    return f"{old}-to-{new}"
