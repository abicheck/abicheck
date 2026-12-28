# SPDX-License-Identifier: Apache-2.0
"""One released exception type and three timings of a cleanup hook."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
from itertools import product

WITNESSES = (
    "hidden-exception-selection",
    "hidden-unwind-cleanup",
    "hidden-nested-rethrow",
    "hidden-exception-retention",
    "hidden-exception-destruction-thread",
    "hidden-exception-provider-unload",
)
EXPORTED_CATCH = "exported-rtti-base-catch"
DECLARED_CATCH = "declared-base-catch"
DIAMOND_CATCH = "declared-diamond-base-catch"
DIAMOND_ACCESS_CATCH = "declared-diamond-public-path-catch"
DIAMOND_JOINT_CATCH = "declared-diamond-joint-catch"
CATCH_MODES = (EXPORTED_CATCH, DECLARED_CATCH)


class Cleanup(IntEnum):
    OMITTED = 0
    BEFORE_THROW = 1
    DURING_UNWIND = 2


@dataclass(frozen=True, slots=True)
class Variant:
    typed_catch: bool
    cleanup: Cleanup

    @property
    def mode(self) -> int:
        return 2 * self.cleanup + self.typed_catch

    @property
    def name(self) -> str:
        handler = "typed" if self.typed_catch else "fallback"
        return f"{handler}-{self.cleanup.name.lower().replace('_', '-')}"

    @property
    def observations(self) -> tuple[int, int]:
        return (17 if self.typed_catch else 0, int(self.cleanup))


VARIANTS = tuple(Variant(catch, phase) for phase in Cleanup for catch in (False, True))
RELEASED = Variant(True, Cleanup.DURING_UNWIND)


class Access(StrEnum):
    PUBLIC = "public"
    PROTECTED = "protected"
    PRIVATE = "private"


ACCESS_MODES = tuple(Access)


def base_match(access: Access) -> int:
    return 17 if access == Access.PUBLIC else 0


@dataclass(frozen=True, slots=True)
class Rethrow:
    replacement: bool
    inner_unwinds: bool

    @property
    def mode(self) -> int:
        return 2 * self.replacement + self.inner_unwinds

    @property
    def name(self) -> str:
        payload = "replacement" if self.replacement else "original"
        cleanup = "during" if self.inner_unwinds else "before"
        return f"{payload}-{cleanup}"

    @property
    def observations(self) -> tuple[int, int]:
        return (29 if self.replacement else 17, 2 if self.inner_unwinds else 1)


RETHROWS = tuple(Rethrow(r, u) for r in (False, True) for u in (False, True))
RELEASED_RETHROW = Rethrow(False, True)


@dataclass(frozen=True, slots=True)
class Retention:
    first: bool
    second: bool

    @property
    def mode(self) -> int:
        return 2 * self.first + self.second

    @property
    def name(self) -> str:
        return f"retain-{self.mode:02b}"

    @property
    def observations(self) -> tuple[int, int]:
        return (int(self.first), int(self.second))


RETENTIONS = tuple(
    Retention(first, second) for first in (False, True) for second in (False, True)
)
RELEASED_RETENTION = Retention(False, False)


class Destruction(IntEnum):
    WORKER_DROP = 0
    WORKER_DRAIN = 1
    MAIN_DRAIN = 2

    @property
    def label(self) -> str:
        return self.name.lower().replace("_", "-")

    @property
    def observations(self) -> tuple[int, int]:
        thread = 2 if self == Destruction.MAIN_DRAIN else 1
        return (thread, int(self) + 1)


DESTRUCTION_MODES = tuple(Destruction)


class ExceptionPin(IntEnum):
    UNLOAD = 0
    KEEP_HANDLE = 1
    NODELETE = 2

    @property
    def label(self) -> str:
        return self.name.lower().replace("_", "-")

    @property
    def observations(self) -> tuple[int, int]:
        # Residency and whether the client safely observed one destructor.
        alive = int(self != ExceptionPin.UNLOAD)
        return (alive, alive)


EXCEPTION_PINS = tuple(ExceptionPin)


class DiamondAxis(StrEnum):
    VIRTUALITY = "virtuality"
    ACCESS = "access"
    JOINT = "joint"


@dataclass(frozen=True, slots=True)
class CatchDiamond:
    left_virtual: bool
    right_virtual: bool
    left_public: bool = True
    right_public: bool = True

    @property
    def label(self) -> str:
        return f"diamond-{int(self.left_virtual)}{int(self.right_virtual)}"

    @property
    def topology(self) -> tuple[bool, bool]:
        return (self.left_virtual, self.right_virtual)

    @property
    def access(self) -> tuple[bool, bool]:
        return (self.left_public, self.right_public)

    def bits(self, axis: DiamondAxis) -> tuple[bool, ...]:
        if axis == DiamondAxis.JOINT:
            return (*self.topology, *self.access)
        return self.topology if axis == DiamondAxis.VIRTUALITY else self.access

    def case_name(self, axis: DiamondAxis) -> str:
        if axis == DiamondAxis.VIRTUALITY:
            return self.label
        return f"{axis.value}-" + "".join(str(int(bit)) for bit in self.bits(axis))

    @property
    def observes(self) -> tuple[int, int]:
        shared = self.left_virtual and self.right_virtual
        caught = shared and (self.left_public or self.right_public)
        return (17 if caught else 0, int(shared))


CATCH_DIAMONDS = tuple(
    CatchDiamond(left, right) for left in (False, True) for right in (False, True)
)
ACCESS_DIAMONDS = tuple(
    CatchDiamond(True, True, left, right)
    for left in (False, True)
    for right in (False, True)
)
JOINT_DIAMONDS = tuple(
    CatchDiamond(lv, rv, lp, rp) for lv, rv, lp, rp in product((False, True), repeat=4)
)


def joint_diamond_basis() -> tuple[tuple[CatchDiamond, CatchDiamond], ...]:
    """One live comparison for each ordered pair of runtime trace classes."""
    separate = CatchDiamond(False, False)
    inaccessible, right_public, left_public, public = ACCESS_DIAMONDS
    return (
        (separate, CatchDiamond(False, True, True, False)),
        (separate, inaccessible),
        (separate, public),
        (inaccessible, separate),
        (inaccessible, inaccessible),
        (inaccessible, public),
        (public, separate),
        (public, inaccessible),
        (right_public, left_public),
    )
