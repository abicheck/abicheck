"""Bound GCC assembler line directives and location-view support."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_location_views import VIEW_OPTIONS

LOC_OPTIONS = ("-gas-loc-support", "-gno-as-loc-support")
LOCVIEW_OPTIONS = ("-gas-locview-support", "-gno-as-locview-support")


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    optimization: str
    version: int
    loc: tuple[str, ...]
    locview: tuple[str, ...]
    views: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            self.optimization,
            f"-gdwarf-{self.version}",
            *self.loc,
            *self.locview,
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
                    for order in (self.loc, self.locview, self.views)
                ),
            )
        )

    @property
    def optimized(self) -> bool:
        return self.optimization == "-O2"

    @property
    def assembler_supports_views(self) -> bool:
        return self.locview[-1:] != (LOCVIEW_OPTIONS[1],)

    @property
    def views_enabled(self) -> bool:
        if self.views:
            return self.views[-1] != VIEW_OPTIONS[1]
        return (
            self.optimized
            and self.loc[-1:] != (LOC_OPTIONS[1],)
            and self.assembler_supports_views
        )

    @property
    def assembler_writes_lines(self) -> bool:
        return self.loc[-1:] != (LOC_OPTIONS[1],) and (
            not self.views_enabled or self.assembler_supports_views
        )

    @property
    def assembler_view_references(self) -> bool:
        return self.optimized and self.views_enabled and self.assembler_supports_views

    @property
    def assembler_rejects(self) -> bool:
        return self.assembler_view_references and not self.assembler_writes_lines

    @property
    def inline_views(self) -> bool:
        return (
            self.optimized
            and self.version == 5
            and self.views[-1:] == (VIEW_OPTIONS[2],)
        )

    @property
    def warns_on_format(self) -> bool:
        return self.version == 4 and self.views[-1:] == (VIEW_OPTIONS[2],)

    @property
    def compiler_settings(self) -> dict[str, str]:
        queried = {
            LOC_OPTIONS[0]: self.loc[-1:] == (LOC_OPTIONS[0],),
            LOCVIEW_OPTIONS[0]: self.locview[-1:] == (LOCVIEW_OPTIONS[0],),
            VIEW_OPTIONS[0]: self.views[-1:] == (VIEW_OPTIONS[0],),
            VIEW_OPTIONS[2]: self.views[-1:] == (VIEW_OPTIONS[2],),
        }
        return {
            flag: "[enabled]" if enabled else "[disabled]"
            for flag, enabled in queried.items()
        }


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        ("-O0", "-O2"),
        (4, 5),
        _orders(LOC_OPTIONS),
        _orders(LOCVIEW_OPTIONS),
        _orders(VIEW_OPTIONS),
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        key: tuple[object, ...] = (
            profile.optimization,
            profile.version,
            profile.assembler_writes_lines,
            profile.views_enabled,
            profile.inline_views,
            profile.assembler_rejects,
        )
        if not artifacts_only:
            key += (tuple(profile.compiler_settings.items()), profile.warns_on_format)
        cover[profile] = selected.setdefault(key, profile)
    return cover
