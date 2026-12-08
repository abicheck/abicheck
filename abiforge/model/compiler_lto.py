"""Bound GCC LTO object formats, link-time precedence and plugin routing."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

LTO, NO_LTO = "-flto", "-fno-lto"
FAT, NO_FAT = "-ffat-lto-objects", "-fno-fat-lto-objects"
PLUGIN, NO_PLUGIN = "-fuse-linker-plugin", "-fno-use-linker-plugin"


def _orders(*options: str) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


COMPILE_LTO = _orders(LTO, NO_LTO)
FAT_ORDERS = _orders(FAT, NO_FAT)
LINK_LTO = _orders(LTO, NO_LTO, "-flto=1", "-flto=2")
PLUGIN_ORDERS = _orders(PLUGIN, NO_PLUGIN)


@dataclass(frozen=True)
class Profile:
    compile_lto: tuple[str, ...]
    fat: tuple[str, ...]
    link_lto: tuple[str, ...]
    plugin: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            "+".join(flag.removeprefix("-") for flag in order) or "default"
            for order in (self.compile_lto, self.fat, self.link_lto, self.plugin)
        )

    @property
    def compile_argv(self) -> tuple[str, ...]:
        return self.compile_lto + self.fat

    @property
    def link_argv(self) -> tuple[str, ...]:
        return self.link_lto + self.plugin

    @property
    def flags(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(self.compile_argv + self.link_argv))

    @property
    def object_format(self) -> str:
        if self.compile_lto[-1:] != (LTO,):
            return "native"
        return "fat" if self.fat[-1:] == (FAT,) else "slim"

    @property
    def explicit_slim(self) -> bool:
        return self.object_format == "slim" and self.fat[-1:] == (NO_FAT,)

    @property
    def disables_lto(self) -> bool:
        switches = tuple(flag for flag in self.link_lto if flag in (LTO, NO_LTO))
        return switches[-1:] == (NO_LTO,)

    @property
    def plugin_loaded(self) -> bool:
        return not self.disables_lto and self.plugin[-1:] != (NO_PLUGIN,)

    @property
    def link_route(self) -> str:
        if self.object_format == "native":
            return "native"
        if self.plugin_loaded:
            return "plugin"
        if self.object_format == "slim":
            return "rejected"
        return "native" if self.disables_lto else "collect2"

    @property
    def wpa_option(self) -> str | None:
        if self.link_route not in ("plugin", "collect2"):
            return None
        valued = tuple(flag for flag in self.link_lto if flag.startswith("-flto="))
        return "-fwpa=2" if valued[-1:] == ("-flto=2",) else "-fwpa"


PROFILES = tuple(
    Profile(*args) for args in product(COMPILE_LTO, FAT_ORDERS, LINK_LTO, PLUGIN_ORDERS)
)


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve exact object variants, routing and the observed WPA request."""
    selected: dict[tuple[str, bool, bool, str, str | None], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.object_format,
                profile.explicit_slim,
                profile.plugin_loaded,
                profile.link_route,
                profile.wpa_option,
            ),
            profile,
        )
        for profile in PROFILES
    }
