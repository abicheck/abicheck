# SPDX-License-Identifier: Apache-2.0
"""One released exception type and three timings of a cleanup hook."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

WITNESSES = ("hidden-exception-selection", "hidden-unwind-cleanup")
EXPORTED_CATCH = "exported-rtti-base-catch"
DECLARED_CATCH = "declared-base-catch"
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
