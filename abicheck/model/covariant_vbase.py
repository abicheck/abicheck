# SPDX-License-Identifier: Apache-2.0
"""Itanium covariant thunks that load virtual adjustment words."""

from __future__ import annotations

import re
from typing import TypeAlias

VbaseWord: TypeAlias = tuple[int, int, int | None]
VbaseWords: TypeAlias = dict[str, dict[str, VbaseWord]]

_CALL_OFFSET = r"(?:hn?[0-9]{1,9}_|vn?[0-9]{1,9}_n?[0-9]{1,9}_)"
_VIRTUAL_RESULT = re.compile(rf"_ZTc{_CALL_OFFSET}v0_n([0-9]{{1,9}})_(N.+)")
_VIRTUAL_RECEIVER = re.compile(
    rf"_ZTcvn?[0-9]{{1,9}}_n([0-9]{{1,9}})_{_CALL_OFFSET}(N.+)"
)


def covariant_vbase_lookup(name: str) -> tuple[str, int] | None:
    """Return the target method and backward vbase displacement in bytes."""
    match = _VIRTUAL_RESULT.fullmatch(name)
    if match is None:
        return None
    distance = int(match[1])
    return ("_Z" + match[2], distance) if distance >= 24 and distance % 8 == 0 else None


def covariant_receiver_lookup(name: str) -> tuple[str, int] | None:
    """Return the target method and backward vcall displacement in bytes."""
    match = _VIRTUAL_RECEIVER.fullmatch(name)
    if match is None:
        return None
    distance = int(match[1])
    return ("_Z" + match[2], distance) if distance >= 24 and distance % 8 == 0 else None
