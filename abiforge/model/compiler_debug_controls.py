"""Bound GNU debugger selections, debug toggles, columns and legacy formats."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_debug_levels import LEVELS, VERSIONS, DebugSettings

GDB_LEVELS = {f"-ggdb{level}": level for level in range(4)}
GDB_OPTIONS = ("-ggdb", *GDB_LEVELS)
_DEBUG_LEVELS = LEVELS | GDB_LEVELS
TOGGLE = ("-gtoggle", "-gno-toggle")
COLUMN = ("-gcolumn-info", "-gno-column-info")
RETIRED = (
    "-gcoff",
    "-gcoff1",
    "-gcoff2",
    "-gcoff3",
    "-gstabs",
    "-gstabs+",
    "-gxcoff",
    "-gxcoff+",
)
VMS = "-gvms"


@dataclass(frozen=True)
class Profile:
    flags: tuple[str, ...]

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    @property
    def settings(self) -> DebugSettings:
        version, level = 5, 0
        for flag in self.flags:
            if flag in VERSIONS or flag in ("-g", "-ggdb", VMS):
                version = VERSIONS.get(flag, version)
                level = max(level, 2)
            elif flag in _DEBUG_LEVELS:
                level = _DEBUG_LEVELS[flag]
        toggles = [flag for flag in self.flags if flag in TOGGLE]
        if toggles[-1:] == [TOGGLE[0]]:
            # The switch applies once after GCC processes the level selectors.
            level = 0 if level else 2
        return DebugSettings(version, level, 32)

    @property
    def columns(self) -> bool:
        choices = [flag for flag in self.flags if flag in COLUMN]
        return choices[-1:] != [COLUMN[1]]

    @property
    def retired(self) -> tuple[str, ...]:
        return tuple(flag for flag in self.flags if flag in RETIRED)

    @property
    def rejection(self) -> tuple[str, str] | None:
        if VMS not in self.flags:
            return None
        for flag in self.flags:
            if flag in VERSIONS:
                second = (
                    "dwarf-2"
                    if self.flags.index(VMS) < self.flags.index(flag)
                    else "vms"
                )
                return (
                    "driver",
                    f"debug format '{second}' conflicts with prior selection",
                )
        if self.settings.level:
            return "frontend", "target system does not support the 'vms' debug format"
        return None


def _orders(options: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options))


def _controls() -> tuple[Profile, ...]:
    levels = ("-g", *LEVELS, *GDB_OPTIONS)
    versions = ((), ("-gdwarf-4",), ("-gdwarf-5",))
    toggles = (*_orders(TOGGLE), (TOGGLE[0],) * 2, (TOGGLE[1],) * 2)
    factorials = (
        Profile(version + level + toggle + columns)
        for version, level, toggle, columns in product(
            versions, ((), *((flag,) for flag in levels)), toggles, _orders(COLUMN)
        )
    )
    ordered_levels = (
        pair
        for pair in permutations(levels, 2)
        if any(flag in GDB_OPTIONS for flag in pair)
    )
    precedence = (
        Profile(version + levels + toggle)
        for version, levels, toggle in product(
            versions[:2], ordered_levels, ((), (TOGGLE[0],))
        )
    )
    return (*factorials, *precedence)


def _legacy() -> tuple[Profile, ...]:
    legacy = (*RETIRED, VMS)
    backgrounds = ("-g0", "-g1", "-g2", "-ggdb", "-gdwarf-4", "-gdwarf-5")
    selectors = (
        (),
        *((flag,) for flag in (*legacy, *backgrounds)),
        *(
            pair
            for flag, debug in product(legacy, backgrounds)
            for pair in ((flag, debug), (debug, flag))
        ),
    )
    single = (
        Profile(flags + warning)
        for flags, warning in product(selectors, ((), ("-w",), ("-Werror",)))
    )
    pairs = (
        Profile(background + pair)
        for background, pair in product(((), ("-g2",)), permutations(legacy, 2))
    )
    return (*single, *pairs)


PROFILES = _controls()
LEGACY_PROFILES = _legacy()


def minimum_cover(
    *, legacy: bool = False, artifacts_only: bool = False
) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in LEGACY_PROFILES if legacy else PROFILES:
        settings = profile.settings
        if legacy:
            key: tuple[object, ...] = (
                (profile.rejection,)
                if profile.rejection
                else (settings if settings.level else None,)
            )
            if not artifacts_only:
                key += (profile.retired,)
        elif artifacts_only and not settings.level:
            key = (None,)
        else:
            key = (settings, profile.columns)
        cover[profile] = selected.setdefault(key, profile)
    return cover
