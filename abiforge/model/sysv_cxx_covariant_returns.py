# SPDX-License-Identifier: Apache-2.0
"""Itanium receiver and result adjustments for fixed hierarchies."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

WITNESSES = (
    "offset-zero-covariant-narrowing",
    "adjusted-covariant-return",
    "virtual-base-covariant-return",
)

Placement = Literal["primary", "secondary", "virtual"]
PLACEMENTS: tuple[Placement, ...] = ("primary", "secondary", "virtual")


@dataclass(frozen=True, slots=True)
class Layout:
    receiver: Placement
    result: Placement
    derived_return: bool

    @property
    def name(self) -> str:
        declared = "payload" if self.derived_return else "token"
        return f"{self.receiver}-receiver-{self.result}-result-{declared}"

    @property
    def result_type(self) -> str:
        return "Payload" if self.derived_return else "Token"

    @property
    def thunk(self) -> str | None:
        implementation = "N7Factory6selectEb"
        receiver = {"primary": "h0_", "secondary": "hn16_", "virtual": "v0_n24_"}[
            self.receiver
        ]
        if self.result != "primary" and self.derived_return:
            result = "v0_n24_" if self.result == "virtual" else "h16_"
            return "_ZTc" + receiver + result + implementation
        return "_ZT" + receiver + implementation if self.receiver != "primary" else None


def cases() -> tuple[tuple[Layout, Layout], ...]:
    return tuple(
        (Layout(receiver, result, old), Layout(receiver, result, new))
        for receiver, result, old, new in product(
            PLACEMENTS, PLACEMENTS, (False, True), (False, True)
        )
    )


def case_name(old: Layout, new: Layout) -> str:
    return f"{old.name}-to-{'payload' if new.derived_return else 'token'}"


def representative(old: Layout, new: Layout) -> tuple[Layout, Layout]:
    if old == new:
        control = Layout("primary", "primary", False)
        return control, control
    result: Placement = "primary" if old.result == "primary" else "secondary"
    return Layout("primary", result, old.derived_return), Layout(
        "primary", result, new.derived_return
    )


def observations(old: Layout, new: Layout) -> tuple[int, ...]:
    direct = int(old.derived_return == new.derived_return or new.result == "primary")
    return (
        direct,
        1,
        16 * (new.receiver != "primary"),
        16 * (new.result != "primary"),
        1,
        1,
        1,
        1,
    )
