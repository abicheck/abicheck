# SPDX-License-Identifier: Apache-2.0
"""Optional second extraction for plain C records in native cells."""

from pathlib import Path
from typing import Any


def recheck(
    old: Path, old_header: Path, new: Path, new_header: Path, record: str
) -> dict[str, Any]:
    from abicheck.workflows.record_assurance import Inputs, check_record

    return check_record(Inputs(old, old_header), Inputs(new, new_header), record)
