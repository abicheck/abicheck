"""Bound GCC literal and named-constant merging across data sections."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import permutations, product


class MergePolicy(StrEnum):
    NONE = "none"
    LITERALS = "literals"
    ALL = "all"


MERGE_OPTIONS = {
    "-fmerge-constants": MergePolicy.LITERALS,
    "-fno-merge-constants": MergePolicy.NONE,
    "-fmerge-all-constants": MergePolicy.ALL,
    "-fno-merge-all-constants": MergePolicy.NONE,
}
DATA_OPTIONS = ("-fdata-sections", "-fno-data-sections")
OPTIMIZATION_LEVELS = ("-O0", "-O2", "-Os")


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    optimization: str
    merge_options: tuple[str, ...]
    data_options: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            (
                self.optimization,
                *(
                    "+".join(order) or "default"
                    for order in (self.merge_options, self.data_options)
                ),
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (self.optimization, *self.merge_options, *self.data_options)

    @property
    def separate_data(self) -> bool:
        return self.data_options[-1:] == (DATA_OPTIONS[0],)

    @property
    def merge_policy(self) -> MergePolicy:
        if not self.merge_options:
            return (
                MergePolicy.NONE if self.optimization == "-O0" else MergePolicy.LITERALS
            )
        configured = MERGE_OPTIONS[self.merge_options[-1]]
        if configured == MergePolicy.ALL and self.separate_data:
            return MergePolicy.LITERALS
        return configured

    @property
    def client_exit(self) -> int:
        return {
            MergePolicy.NONE: 40,
            MergePolicy.LITERALS: 41,
            MergePolicy.ALL: 43,
        }[self.merge_policy]


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        OPTIMIZATION_LEVELS, _orders(tuple(MERGE_OPTIONS)), _orders(DATA_OPTIONS)
    )
)


def minimum_cover(*, linked_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[str, MergePolicy, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.optimization,
                profile.merge_policy,
                profile.separate_data and not linked_only,
            ),
            profile,
        )
        for profile in PROFILES
    }
