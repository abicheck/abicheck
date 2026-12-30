# SPDX-License-Identifier: Apache-2.0
"""Expose the checker observation used by the dependency-free Lean audit."""

from abicheck.extract.sysv_return_instructions import return_state


def return_state_mask(code: bytes) -> int | None:
    """Read the checker mask for a concrete sequence without opening an ELF."""
    effect = return_state(code)
    return int(effect) if effect is not None else None
