"""Bound GNU variable tracking and DWARF location-view choice precedence."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from itertools import permutations, product

TRACKING_OPTIONS = ("-fvar-tracking", "-fno-var-tracking")
ASSIGNMENT_OPTIONS = ("-fvar-tracking-assignments", "-fno-var-tracking-assignments")
VIEW_OPTIONS = (
    "-gvariable-location-views",
    "-gno-variable-location-views",
    "-gvariable-location-views=incompat5",
)


class ViewMode(StrEnum):
    NONE = "none"
    SEPARATE = "separate"
    INLINE = "inline"
    ENTRY_ONLY = "entry-only"


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    optimization: str
    version: int
    tracking: tuple[str, ...]
    assignments: tuple[str, ...]
    views: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            self.optimization,
            f"-gdwarf-{self.version}",
            *self.tracking,
            *self.assignments,
            *self.views,
        )

    @property
    def name(self) -> str:
        return "--".join(
            (
                self.optimization.removeprefix("-"),
                f"dwarf{self.version}",
                *(
                    "+".join(order) or "default"
                    for order in (self.tracking, self.assignments, self.views)
                ),
            )
        )

    @property
    def tracking_state(self) -> tuple[bool | None, bool | None]:
        enabled = (
            self.tracking[-1] == TRACKING_OPTIONS[0]
            if self.tracking
            else self.optimization == "-O2"
        )
        assignments = (
            self.assignments[-1] == ASSIGNMENT_OPTIONS[0]
            if self.assignments
            else enabled
        )
        if not enabled and assignments:
            # GCC leaves both query fields blank for this deferred setting.
            return None, None
        return enabled, assignments

    @property
    def view_option(self) -> str | None:
        return self.views[-1] if self.views else None

    @property
    def warns_on_views(self) -> bool:
        return self.version == 4 and self.view_option == VIEW_OPTIONS[2]

    @property
    def artifact_view(self) -> ViewMode:
        enabled, _ = self.tracking_state
        requested = (
            enabled is not False
            if self.view_option is None
            else self.view_option != VIEW_OPTIONS[1]
        )
        if not requested:
            return ViewMode.NONE
        if enabled is not True:
            return ViewMode.ENTRY_ONLY if self.optimization == "-O2" else ViewMode.NONE
        if self.version == 5 and self.view_option == VIEW_OPTIONS[2]:
            return ViewMode.INLINE
        return ViewMode.SEPARATE

    @property
    def compiler_settings(self) -> dict[str, str]:
        enabled, assignments = self.tracking_state
        queried = {
            TRACKING_OPTIONS[0]: enabled,
            ASSIGNMENT_OPTIONS[0]: assignments,
            VIEW_OPTIONS[0]: self.view_option == VIEW_OPTIONS[0],
            VIEW_OPTIONS[2]: self.view_option == VIEW_OPTIONS[2],
        }
        return {
            name: "" if value is None else "[enabled]" if value else "[disabled]"
            for name, value in queried.items()
        }


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        ("-O0", "-O2"),
        (4, 5),
        _orders(TRACKING_OPTIONS),
        _orders(ASSIGNMENT_OPTIONS),
        _orders(VIEW_OPTIONS),
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        enabled, assignments = profile.tracking_state
        key: tuple[object, ...] = (
            profile.optimization,
            profile.version,
            enabled is True,
            assignments is True,
            profile.artifact_view,
        )
        if not artifacts_only:
            key += (tuple(profile.compiler_settings.items()), profile.warns_on_views)
        cover[profile] = selected.setdefault(key, profile)
    return cover
