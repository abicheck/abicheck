# SPDX-License-Identifier: Apache-2.0
"""DPC++ aspect numbering used by the compiler that wrote the image."""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import IntEnum


class AspectLayout(IntEnum):
    # Persisted as an integer in the kernel requirements row.
    ONEAPI_2025_3 = 1
    ONEAPI_2026_2 = 2


_INTEL_PRODUCER = re.compile(
    r"Intel\(R\) oneAPI DPC\+\+/C\+\+ Compiler (\d+\.\d+)\.\d+\b"
)
_RELEASE_LAYOUTS = {
    "2025.3": AspectLayout.ONEAPI_2025_3,
    "2026.2": AspectLayout.ONEAPI_2026_2,
}


def producer_aspect_layout(strings: Iterable[str]) -> tuple[bool, AspectLayout | None]:
    """Identify a layout if all Intel DPC++ producer stamps agree on it.

    Multiple patch releases of a single layout can occur in a linked ELF.
    Mixed or unrecognized releases cannot identify an image's numbering.
    """
    layouts = {
        _RELEASE_LAYOUTS.get(match[1])
        for value in strings
        if (match := _INTEL_PRODUCER.match(value.strip())) is not None
    }
    return bool(layouts), next(iter(layouts)) if len(layouts) == 1 else None
