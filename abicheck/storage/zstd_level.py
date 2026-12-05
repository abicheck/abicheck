# SPDX-License-Identifier: Apache-2.0
"""The zstd level a baseline-class snapshot write uses (ADR-059).

``ZSTD_LEVEL_BASELINE`` (19) is right for a published baseline,
but a snapshot made and read in the same CI run (a default-branch snapshot
rebuilt on each cache miss) pays its write cost every time: measured on a
oneDAL SDK release, 110 s at 19 vs 0.49 s at 3, for 10.7 vs 16.9 MB.
:data:`ZSTD_LEVEL_ENV` lowers it for one process. The level changes only the
stored bytes; the decoded document is the same.
"""

from __future__ import annotations

import os

__all__ = ["ZSTD_LEVEL_BASELINE", "ZSTD_LEVEL_ENV", "baseline_zstd_level"]

#: Re-exported by ``snapshot_io``, which documents the measurement behind it.
ZSTD_LEVEL_BASELINE = 19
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
