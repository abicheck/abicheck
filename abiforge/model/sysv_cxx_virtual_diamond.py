# SPDX-License-Identifier: Apache-2.0
"""Fixed Itanium virtual diamonds with an elementary root slot transposition."""

from dataclasses import dataclass
from typing import Literal

Method = Literal["alpha", "beta", "gamma"]
Order = tuple[Method, Method, Method]
METHODS: Order = ("alpha", "beta", "gamma")
VALUES = {"alpha": 17, "beta": 29, "gamma": 43}
WITNESS = "cxx-virtual-diamond-dispatch"

ORDERS: tuple[Order, ...] = (
    METHODS,
    ("beta", "alpha", "gamma"),
    ("gamma", "beta", "alpha"),
    ("alpha", "gamma", "beta"),
)


@dataclass(frozen=True)
class Edit:
    right_primary: bool
    old: Order
    new: Order

    @property
    def broken(self) -> bool:
        return self.old != self.new

    @property
    def name(self) -> str:
        branch = "right" if self.right_primary else "left"
        return f"{branch}-{order_name(self.old)}-to-{order_name(self.new)}"


def order_name(order: Order) -> str:
    return "-".join(order)


def edits() -> tuple[Edit, ...]:
    pairs = [(METHODS, METHODS)]
    for order in ORDERS[1:]:
        pairs.extend(((METHODS, order), (order, METHODS)))
    return tuple(
        Edit(branch, old, new) for branch in (False, True) for old, new in pairs
    )


def representative(edit: Edit) -> Edit:
    return Edit(False, edit.old, edit.new)


def native(edit: Edit, *, audit: bool) -> tuple[int, ...]:
    probes = (*METHODS, *METHODS) if audit else ("alpha", "beta")
    calls = tuple(
        value
        for method in probes
        for value in (VALUES[edit.new[edit.old.index(method)]], 1)
    )
    if not audit:
        return calls
    offsets = (16, 32) if edit.right_primary else (32, 16)
    return (1, *offsets, *calls)
