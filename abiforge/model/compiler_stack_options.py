"""Bound x86-64 GCC red-zone, stack realignment and alignment guarantees."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

RED_ZONE = ("-mred-zone", "-mno-red-zone")
REALIGN = ("-mstackrealign", "-mno-stackrealign")
PREFERRED = "-mpreferred-stack-boundary="
INCOMING = "-mincoming-stack-boundary="


def _boolean_orders(flags: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


def _boundary_orders(flag: str) -> tuple[tuple[str, ...], ...]:
    low, usual, high = (f"{flag}{bits}" for bits in (3, 4, 5))
    return ((), (low,), (usual,), (high,), (low, high), (high, low))


@dataclass(frozen=True)
class Profile:
    red_zone: tuple[str, ...] = ()
    realign: tuple[str, ...] = ()
    preferred: tuple[str, ...] = ()
    incoming: tuple[str, ...] = ()

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.red_zone, *self.realign, *self.preferred, *self.incoming)

    @property
    def name(self) -> str:
        return "/".join(
            "+".join(order) or "default"
            for order in (self.red_zone, self.realign, self.preferred, self.incoming)
        )

    @property
    def red_zone_enabled(self) -> bool:
        return self.red_zone[-1:] != (RED_ZONE[1],)

    @property
    def realign_enabled(self) -> bool:
        return self.realign[-1:] == (REALIGN[0],)

    @property
    def preferred_option(self) -> int:
        return int(self.preferred[-1].split("=")[1]) if self.preferred else 0

    @property
    def incoming_option(self) -> int:
        return int(self.incoming[-1].split("=")[1]) if self.incoming else 0

    @property
    def preferred_bits(self) -> int:
        return self.preferred_option or 4

    @property
    def compiler_key(self) -> tuple[bool, bool, int, int]:
        return (
            self.red_zone_enabled,
            self.realign_enabled,
            self.preferred_option,
            self.incoming_option,
        )

    @property
    def frame_key(self) -> tuple[bool, int, int | None]:
        preferred = self.preferred_bits
        incoming = self.incoming_option
        if self.realign_enabled and not incoming and preferred >= 4:
            # With no explicit incoming guarantee, the option forces realignment.
            return self.red_zone_enabled, preferred, None
        # The vector local needs 16-byte alignment and the outgoing call uses
        # the preferred alignment. Stronger incoming guarantees are redundant.
        return (
            self.red_zone_enabled,
            preferred,
            min(incoming or preferred, max(4, preferred)),
        )


PROFILES = (
    *(
        Profile(*parts)
        for parts in product(
            _boolean_orders(RED_ZONE),
            _boolean_orders(REALIGN),
            _boundary_orders(PREFERRED),
            _boundary_orders(INCOMING),
        )
    ),
    *(Profile(preferred=(f"{PREFERRED}{bits}",)) for bits in range(6, 13)),
    *(Profile(incoming=(f"{INCOMING}{bits}",)) for bits in range(6, 13)),
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    return {
        profile: selected.setdefault(
            profile.frame_key if artifacts_only else profile.compiler_key, profile
        )
        for profile in PROFILES
    }
