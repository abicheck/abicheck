# SPDX-License-Identifier: Apache-2.0
"""Constructor and destructor variants a snapshot describes under another one.

Debug info describes one entry of a ``C1``/``C2`` or ``D0``/``D1``/``D2``
family per emitted body, so the variants that share a body appear under one
name only. Whether two builds spell the same variant is then a question of
which bodies the compiler merged, not of the library's interface.
"""

from __future__ import annotations

from collections.abc import Callable

from ..model import AbiSnapshot
from ..model.name_decoration.itanium_structors import complete_object_spelling

__all__ = ["described_as_variant"]


def described_as_variant(snap: AbiSnapshot) -> Callable[[str], bool]:
    """Whether *snap*, read from debug info, describes a mangled name's family."""
    if snap.from_headers:
        return lambda _symbol: False
    families = {
        family
        for fn in snap.declarations.functions
        if (family := complete_object_spelling(fn.mangled)) is not None
    }
    return lambda symbol: complete_object_spelling(symbol) in families
