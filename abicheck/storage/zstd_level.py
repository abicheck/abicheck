# SPDX-License-Identifier: Apache-2.0
"""The zstd level a baseline-class snapshot write uses (ADR-059).

``ZSTD_LEVEL_BASELINE`` is 11, the knee of the measured curve on real
snapshots (ADR-059's 2026-12 amendment): within 6-19% of level 19's size at
10-55x less compression time. Level 19 cost 110 s on a oneDAL SDK release.
:data:`ZSTD_LEVEL_ENV` picks another level for one process (19 for a
size-critical archive, 3 for a throwaway CI snapshot). The level changes only the
stored bytes; the decoded document is the same.
"""

from __future__ import annotations

import os

__all__ = ["ZSTD_LEVEL_BASELINE", "ZSTD_LEVEL_ENV", "baseline_zstd_level"]

#: Re-exported by ``snapshot_io``, which documents the measurement behind it.
ZSTD_LEVEL_BASELINE = 11
ZSTD_LEVEL_ENV = "ABICHECK_SNAPSHOT_ZSTD_LEVEL"
_ZSTD_LEVEL_RANGE = range(1, 23)


def baseline_zstd_level(explicit: int | None = None) -> int:
    """*explicit* when given; else the :data:`ZSTD_LEVEL_ENV` level when it
    names one in 1..22; else :data:`ZSTD_LEVEL_BASELINE`."""
    if explicit is not None:
        return explicit
    try:
        level = int(os.environ.get(ZSTD_LEVEL_ENV, "").strip())
    except ValueError:
        return ZSTD_LEVEL_BASELINE
    return level if level in _ZSTD_LEVEL_RANGE else ZSTD_LEVEL_BASELINE
