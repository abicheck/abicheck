# SPDX-License-Identifier: Apache-2.0
"""Check the 32-bit exit argument against three owners with parent status 123.

python -B -m formal.experiments.discover_overflow --out /tmp/overflow --compiler gcc
python -B -m formal.experiments.discover_overflow --replay /tmp/overflow

The old and overflowing pairs agree after the client's 32-bit shift and add.
The third pair agrees only after the parent observes the low byte. Reuse
each complete process trace unchanged for all three Lean inspections.
"""

from __future__ import annotations

from pathlib import Path

from .alias_reads import Case
from .discover_pairs import matrix_check, run
from .owner_reads import PRIMARY
from .seal_compare import Report

VARIANTS = {
    "old": PRIMARY["disjoint"],
    "overflow": Case("overflow", (0, 4), (0xFFFFFFFF, 139, 0)),
    "higher": Case("higher", (0, 4), (8, 251, 0)),
}
ARGUMENTS = {"old": 123, "overflow": 123, "higher": 379}


def check(root: Path) -> Report:
    report = matrix_check(root, VARIANTS, ARGUMENTS)
    for name, row in report["by_trace"].items():
        row["exit_argument"] = ARGUMENTS[name]
    return report


if __name__ == "__main__":
    run(__doc__, VARIANTS, check)
