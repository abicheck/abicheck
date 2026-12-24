# SPDX-License-Identifier: Apache-2.0
"""Records a snapshot's debug info names but never defines.

A compiler writes only a declaration for a type a unit does not need complete,
or whose key function another unit defines. The name is there; the layout is not.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot

__all__ = ["UNDEFINED_RECORDS_KEY", "undefined_records"]

#: Its key in ``AbiSnapshot.dump_provenance``.
UNDEFINED_RECORDS_KEY = "undefined_records"


def undefined_records(snap: AbiSnapshot) -> frozenset[str]:
    """Qualified names of the records *snap* only declares (empty with headers,
    which decide what is defined)."""
    stated = (snap.dump_provenance or {}).get(UNDEFINED_RECORDS_KEY)
    if snap.from_headers or not isinstance(stated, list):
        return frozenset()
    return frozenset(name for name in stated if isinstance(name, str))
