# SPDX-License-Identifier: Apache-2.0
"""Per-component preservation across two decoded SysV AMD64 return paths."""

from ..model.sysv_return_state import STATE_NAMES


def return_operands(
    prior: int | None, replacement: int | None
) -> tuple[str, str] | None:
    """A missing observation supplies no evidence about what the caller can rely on."""
    if prior is None or replacement is None:
        return None
    lost = replacement & ~prior
    if not lost:
        return None
    affected = ", ".join(label for bit, label in STATE_NAMES.items() if lost & bit)
    before = f"preserved: {affected}" if prior else "ABI state preserved"
    return before, affected
