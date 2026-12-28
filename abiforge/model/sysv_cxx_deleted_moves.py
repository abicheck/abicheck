# SPDX-License-Identifier: Apache-2.0
"""Compiler-specific transports for a move-only base and its derived record."""

from __future__ import annotations

from enum import StrEnum

WITNESSES = ("move-constructor-call-transport", "gcc-inherited-immovable-argument")


class Mode(StrEnum):
    COPY_AND_MOVE = "copy-and-move"
    TRIVIAL_MOVE_ONLY = "trivial-move-only"
    NONTRIVIAL_MOVE_ONLY = "nontrivial-move-only"
    IMMOVABLE = "immovable"

    @property
    def indirect(self) -> bool:
        return self in (self.NONTRIVIAL_MOVE_ONLY, self.IMMOVABLE)


class Argument(StrEnum):
    REGISTER = "register"
    REFERENCE = "invisible-reference"
    STACK = "stack"


def inherited_argument(mode: Mode, *, clang: bool) -> Argument:
    if not mode.indirect:
        return Argument.REGISTER
    if not clang and mode == Mode.IMMOVABLE:
        return Argument.STACK
    return Argument.REFERENCE


def case_name(old: Mode, new: Mode) -> str:
    return f"{old}-to-{new}"


def representative(old: Mode, new: Mode) -> tuple[Mode, Mode]:
    if old == new:
        return Mode.COPY_AND_MOVE, Mode.COPY_AND_MOVE
    if old == Mode.IMMOVABLE and not new.indirect:
        return Mode.NONTRIVIAL_MOVE_ONLY, new
    return old, new


def argument_observation(old: Argument, new: Argument) -> int:
    if old == new:
        return 1
    if new == Argument.STACK:
        return 3
    return 2 if new == Argument.REFERENCE else 0


def observations(old: Mode, new: Mode, *, clang: bool = False) -> tuple[int, ...]:
    base_arg = 1 if old.indirect == new.indirect else 2 if new.indirect else 0
    returned = int(old.indirect == new.indirect)
    box = 61 if new.indirect and not old.indirect else 23
    derived_arg = argument_observation(
        inherited_argument(old, clang=False), inherited_argument(new, clang=clang)
    )
    return base_arg, returned, box, derived_arg, returned, box
