# SPDX-License-Identifier: Apache-2.0
"""Same exported virtual method, two receiver adjustments."""

WITNESS = "virtual-base-method-vcall-word"
THUNK = "_ZTv0_n24_N1D5tokenEv"
ADDRESS_POINT = 80
WORD_OFFSET = 56


def word(adjusted: bool) -> int:
    return 8 if adjusted else -16


def observe(adjusted: bool) -> int:
    return 202 if adjusted else 101
