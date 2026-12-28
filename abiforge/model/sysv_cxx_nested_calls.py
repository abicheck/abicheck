# SPDX-License-Identifier: Apache-2.0
"""Three two-eightbyte nested layouts with one integer and one payload word."""

from __future__ import annotations

from enum import StrEnum

WITNESSES = ("nested-eightbyte-order", "nested-eightbyte-register-class")

CODE = 17
PAYLOAD = 0x3FF0000000000000  # IEEE 754: 1.0
GP_ARG = 0x4000000000000000  # 2.0
SSE_ARG = 0x4008000000000000  # 3.0
GP_RETURN = 0x4014000000000000  # 5.0
SSE_RETURN = 0x4018000000000000  # 6.0


class Layout(StrEnum):
    INTEGER_SSE = "integer-sse"
    SSE_INTEGER = "sse-integer"
    INTEGER_INTEGER = "integer-integer"

    @property
    def reversed_fields(self) -> bool:
        return self == self.SSE_INTEGER

    @property
    def integer_payload(self) -> bool:
        return self == self.INTEGER_INTEGER

    @property
    def classes(self) -> str:
        return f"regs({self.value.upper().replace('-', ',')})"


def case_name(old: Layout, new: Layout) -> str:
    return f"{old}-to-{new}"


def representative(old: Layout, new: Layout) -> tuple[Layout, Layout]:
    return (Layout.INTEGER_SSE, Layout.INTEGER_SSE) if old == new else (old, new)


def observations(old: Layout, new: Layout) -> tuple[int, int, int, int, int, int]:
    arg, returned = PAYLOAD, PAYLOAD
    if old.integer_payload != new.integer_payload:
        arg, returned = (
            (SSE_ARG, GP_RETURN) if old.integer_payload else (GP_ARG, SSE_RETURN)
        )
    stack = (CODE, PAYLOAD)
    if old.reversed_fields != new.reversed_fields:
        stack = (PAYLOAD, CODE)
    return CODE, arg, *stack, CODE, returned
