"""Bound GCC statement frontiers, inline points and location-view resets."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_location_views import VIEW_OPTIONS

STATEMENT_OPTIONS = ("-gstatement-frontiers", "-gno-statement-frontiers")
INLINE_OPTIONS = ("-ginline-points", "-gno-inline-points")
RESET_OPTIONS = (
    "-ginternal-reset-location-views",
    "-gno-internal-reset-location-views",
)


def _orders(options: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options))


@dataclass(frozen=True)
class ArtifactPolicy:
    statements: bool
    inline: bool
    views: bool
    internal_reset: bool


@dataclass(frozen=True)
class Profile:
    optimization: str
    version: int
    views: tuple[str, ...]
    statements: tuple[str, ...]
    inline: tuple[str, ...]
    reset: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            self.optimization,
            f"-gdwarf-{self.version}",
            *self.views,
            *self.statements,
            *self.inline,
            *self.reset,
        )

    @property
    def name(self) -> str:
        return "--".join(
            (
                self.optimization.removeprefix("-"),
                f"dwarf{self.version}",
                *(
                    "+".join(order) or "default"
                    for order in (
                        self.views,
                        self.statements,
                        self.inline,
                        self.reset,
                    )
                ),
            )
        )

    @property
    def optimized(self) -> bool:
        return self.optimization == "-O2"

    @property
    def statement_enabled(self) -> bool:
        return (
            self.statements[-1] == STATEMENT_OPTIONS[0]
            if self.statements
            else self.optimized
        )

    @property
    def views_enabled(self) -> bool:
        return self.views[-1] == VIEW_OPTIONS[0] if self.views else self.optimized

    @property
    def artifact_policy(self) -> ArtifactPolicy:
        statements = self.statement_enabled
        views = self.views_enabled
        inline = statements and (
            self.inline[-1] == INLINE_OPTIONS[0] if self.inline else views
        )
        reset = views and self.reset[-1:] == (RESET_OPTIONS[0],)
        if not self.optimized:
            # At -O0 this fixture has no location lists. Views only affect an
            # inline entry when enabled and not reset internally.
            return ArtifactPolicy(
                statements, inline, inline and views and not reset, False
            )
        return ArtifactPolicy(statements, inline, views, reset)

    @property
    def warns_on_reset(self) -> bool:
        return not self.views_enabled and self.reset[-1:] == (RESET_OPTIONS[0],)

    @property
    def warns_on_inline(self) -> bool:
        return not self.statement_enabled and self.inline[-1:] == (INLINE_OPTIONS[0],)

    @property
    def compiler_settings(self) -> dict[str, str]:
        queried = {
            STATEMENT_OPTIONS[0]: self.statement_enabled,
            INLINE_OPTIONS[0]: self.inline[-1:] == (INLINE_OPTIONS[0],),
            RESET_OPTIONS[0]: self.reset[-1:] != (RESET_OPTIONS[1],),
            VIEW_OPTIONS[0]: self.views[-1:] == (VIEW_OPTIONS[0],),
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
        ((), (VIEW_OPTIONS[0],), (VIEW_OPTIONS[1],)),
        _orders(STATEMENT_OPTIONS),
        _orders(INLINE_OPTIONS),
        _orders(RESET_OPTIONS),
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        key: tuple[object, ...] = (
            profile.optimization,
            profile.version,
            profile.artifact_policy,
        )
        if not artifacts_only:
            key += (
                tuple(profile.compiler_settings.items()),
                profile.warns_on_reset,
                profile.warns_on_inline,
            )
        cover[profile] = selected.setdefault(key, profile)
    return cover
