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
DIAMOND_PRIVATE_CATCH = "declared-diamond-private-path-catch"
DIAMOND_RANKED_JOINT_CATCH = "declared-diamond-ranked-joint-catch"
DIAMOND_OUTER_ACCESS_CATCH = "declared-diamond-outer-access-catch"
DIAMOND_FULL_RUNTIME_CATCH = "declared-diamond-full-runtime-catch"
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
    RANKED_ACCESS = "ranked-access"
    RANKED_JOINT = "ranked-joint"
    OUTER_ACCESS = "outer-access"
    FULL_RUNTIME = "full-runtime"


@dataclass(frozen=True, slots=True)
class CatchDiamond:
    left_virtual: bool
    right_virtual: bool
    left_access: Access = Access.PUBLIC
    right_access: Access = Access.PUBLIC
    left_outer: Access = Access.PUBLIC
    right_outer: Access = Access.PUBLIC

    @property
    def label(self) -> str:
        return f"diamond-{int(self.left_virtual)}{int(self.right_virtual)}"

    @property
    def topology(self) -> tuple[bool, bool]:
        return (self.left_virtual, self.right_virtual)

    @property
    def access(self) -> tuple[Access, Access]:
        return self.left_access, self.right_access

    @property
    def outer_access(self) -> tuple[Access, Access]:
        return self.left_outer, self.right_outer

    def edge_values(self, axis: DiamondAxis) -> tuple[int, ...]:
        if axis in {DiamondAxis.OUTER_ACCESS, DiamondAxis.FULL_RUNTIME}:
            ranks = tuple(
                ACCESS_MODES.index(access)
                for access in (*self.outer_access, *self.access)
            )
            return (
                (*self.topology, *ranks) if axis == DiamondAxis.FULL_RUNTIME else ranks
            )
        if axis in {DiamondAxis.RANKED_ACCESS, DiamondAxis.RANKED_JOINT}:
            ranks = tuple(ACCESS_MODES.index(access) for access in self.access)
            return (
                (*self.topology, *ranks) if axis == DiamondAxis.RANKED_JOINT else ranks
            )
        public = tuple(access == Access.PUBLIC for access in self.access)
        if axis == DiamondAxis.JOINT:
            return (*self.topology, *public)
        return self.topology if axis == DiamondAxis.VIRTUALITY else public

    def case_name(self, axis: DiamondAxis) -> str:
        if axis == DiamondAxis.VIRTUALITY:
            return self.label
        return f"{axis.value}-" + "".join(
            str(int(value)) for value in self.edge_values(axis)
        )

    @property
    def observes(self) -> tuple[int, int]:
        shared = self.left_virtual and self.right_virtual
        caught = shared and any(
            inner == outer == Access.PUBLIC
            for inner, outer in zip(self.access, self.outer_access, strict=True)
        )
        return (17 if caught else 0, int(shared))


CATCH_DIAMONDS = tuple(
    CatchDiamond(left, right) for left in (False, True) for right in (False, True)
)
ACCESS_DIAMONDS = tuple(
    CatchDiamond(True, True, left, right)
    for left, right in product((Access.PROTECTED, Access.PUBLIC), repeat=2)
)
JOINT_DIAMONDS = tuple(
    CatchDiamond(lv, rv, lp, rp)
    for lv, rv, lp, rp in product(
        (False, True),
        (False, True),
        (Access.PROTECTED, Access.PUBLIC),
        (Access.PROTECTED, Access.PUBLIC),
    )
)
RANKED_ACCESS_DIAMONDS = tuple(
    CatchDiamond(True, True, left, right)
    for left, right in product(reversed(ACCESS_MODES), repeat=2)
)
RANKED_JOINT_DIAMONDS = tuple(
    CatchDiamond(lv, rv, left, right)
    for lv, rv, left, right in product(
        (False, True), (False, True), reversed(ACCESS_MODES), reversed(ACCESS_MODES)
    )
)
OUTER_ACCESS_DIAMONDS = tuple(
    CatchDiamond(True, True, la, ra, lo, ro)
    for lo, ro, la, ra in product(
        reversed(ACCESS_MODES),
        reversed(ACCESS_MODES),
        (Access.PROTECTED, Access.PUBLIC),
        (Access.PROTECTED, Access.PUBLIC),
    )
)
_RANKED_ACCESS = tuple(reversed(ACCESS_MODES))
FULL_DIAMONDS = tuple(
    CatchDiamond(lv, rv, la, ra, lo, ro)
    for lv, rv, lo, ro, la, ra in product(
        (False, True),
        (False, True),
        _RANKED_ACCESS,
        _RANKED_ACCESS,
        _RANKED_ACCESS,
        _RANKED_ACCESS,
    )
)


def full_diamond_runtime_basis() -> tuple[CatchDiamond, CatchDiamond, CatchDiamond]:
    """One provider for each of the three old-client traces."""
    return (
        CatchDiamond(
            False, True, Access.PUBLIC, Access.PROTECTED, Access.PRIVATE, Access.PUBLIC
        ),
        CatchDiamond(
            True, True, Access.PRIVATE, Access.PUBLIC, Access.PUBLIC, Access.PROTECTED
        ),
        CatchDiamond(True, True),
    )


def joint_diamond_basis() -> tuple[tuple[CatchDiamond, CatchDiamond], ...]:
    """One live comparison for each ordered pair of runtime trace classes."""
    separate = CatchDiamond(False, False)
    inaccessible, right_public, left_public, public = ACCESS_DIAMONDS
    return (
        (separate, CatchDiamond(False, True, Access.PUBLIC, Access.PROTECTED)),
        (separate, inaccessible),
        (separate, public),
        (inaccessible, separate),
        (inaccessible, inaccessible),
        (inaccessible, public),
        (public, separate),
        (public, inaccessible),
        (right_public, left_public),
    )


def ranked_access_diamond_basis() -> tuple[tuple[CatchDiamond, CatchDiamond], ...]:
    """Exercise each ordered trace, including narrowing with a stable handler."""
    private = CatchDiamond(True, True, Access.PRIVATE, Access.PRIVATE)
    new_public = CatchDiamond(True, True, Access.PRIVATE, Access.PUBLIC)
    protected_private = CatchDiamond(True, True, Access.PROTECTED, Access.PRIVATE)
    public_private = CatchDiamond(True, True, Access.PUBLIC, Access.PRIVATE)
    public_protected = CatchDiamond(True, True, Access.PUBLIC, Access.PROTECTED)
    return (
        (protected_private, private),
        (private, new_public),
        (public_private, private),
        (public_protected, public_private),
    )


def ranked_joint_diamond_basis() -> tuple[tuple[CatchDiamond, CatchDiamond], ...]:
    """Replay each ordered pair of frozen-client traces with a private path."""
    layouts = (
        CatchDiamond(False, False, Access.PRIVATE, Access.PRIVATE),
        CatchDiamond(True, True, Access.PRIVATE, Access.PRIVATE),
        CatchDiamond(True, True, Access.PUBLIC, Access.PRIVATE),
    )
    return tuple(product(layouts, layouts))


def outer_access_diamond_basis() -> tuple[tuple[CatchDiamond, CatchDiamond], ...]:
    """Preserve both traces and test masking by the outer edge."""
    hidden = CatchDiamond(
        True, True, left_outer=Access.PRIVATE, right_outer=Access.PRIVATE
    )
    public = CatchDiamond(True, True)
    layouts = (hidden, public)
    return tuple(product(layouts, layouts))
