# SPDX-License-Identifier: Apache-2.0
"""Two independent Itanium call-triviality changes with invariant value layouts."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("nontrivial-copy-parameter", "nontrivial-destructor-return")


@dataclass(frozen=True, slots=True)
class Layout:
    user_copy: bool
    user_destructor: bool

    @property
    def name(self) -> str:
        parameter = "copy" if self.user_copy else "trivial-copy"
        result = "destructor" if self.user_destructor else "trivial-destructor"
        return f"{parameter}-{result}"


LAYOUTS = tuple(Layout(copy, dtor) for copy, dtor in product((False, True), repeat=2))


def case_name(old: Layout, new: Layout) -> str:
    return f"{old.name}-to-{new.name}"


def representative(old: Layout, new: Layout) -> tuple[Layout, Layout]:
    copy = old.user_copy != new.user_copy
    destructor = old.user_destructor != new.user_destructor
    return (
        Layout(copy and old.user_copy, destructor and old.user_destructor),
        Layout(copy and new.user_copy, destructor and new.user_destructor),
    )


def observations(old: Layout, new: Layout) -> tuple[int, int, int]:
    argument = 1
    if old.user_copy != new.user_copy:
        argument = 0 if old.user_copy else 2
    returned = int(old.user_destructor == new.user_destructor)
    box = 61 if new.user_destructor and not old.user_destructor else 23
    return argument, returned, box
