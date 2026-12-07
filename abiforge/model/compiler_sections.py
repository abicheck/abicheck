"""Bound per-symbol sections and linker garbage collection with explicit roots."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

FUNCTION_SWITCHES = ("-ffunction-sections", "-fno-function-sections")
DATA_SWITCHES = ("-fdata-sections", "-fno-data-sections")
GC_SWITCHES = ("--gc-sections", "--no-gc-sections")
DEAD_FUNCTION = "dead_fn"
DEAD_DATA = "dead_data"
LIVE_FUNCTION = "live_fn"
LIVE_DATA = "live_data"
PROBE = "dep_probe"


def switch_orders(pair: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    positive, negative = pair
    return (), (positive,), (negative,), pair, (negative, positive)


@dataclass(frozen=True)
class Root:
    transport: str
    symbol: str

    @property
    def name(self) -> str:
        return f"{self.transport}-{self.symbol}"

    @property
    def argv(self) -> tuple[str, ...]:
        option = f"--undefined={self.symbol}"
        return (f"-Wl,{option}",) if self.transport == "wl" else ("-Xlinker", option)

    @property
    def flag(self) -> str:
        return " ".join(self.argv)


ROOTS = tuple(
    Root(*parts) for parts in product(("wl", "xlinker"), (DEAD_FUNCTION, DEAD_DATA))
)
ROOT_ORDERS = (
    (),
    *((root,) for root in ROOTS),
    *((a, b) for a, b in permutations(ROOTS, 2) if a.symbol != b.symbol),
)


@dataclass(frozen=True)
class Profile:
    function_flags: tuple[str, ...]
    data_flags: tuple[str, ...]
    gc_flags: tuple[str, ...]
    roots: tuple[Root, ...]

    @property
    def name(self) -> str:
        fields = (
            self.function_flags,
            self.data_flags,
            self.gc_flags,
            tuple(root.name for root in self.roots),
        )
        return "--".join(
            "+".join(term.lstrip("-") for term in field) or "default"
            for field in fields
        )

    @property
    def compile_argv(self) -> tuple[str, ...]:
        return self.function_flags + self.data_flags

    @property
    def link_argv(self) -> tuple[str, ...]:
        return (
            *(f"-Wl,{flag}" for flag in self.gc_flags),
            *(arg for root in self.roots for arg in root.argv),
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            *self.compile_argv,
            *(f"-Wl,{flag}" for flag in self.gc_flags),
            *dict.fromkeys(root.flag for root in self.roots),
        )

    @property
    def object_sections(self) -> dict[str, str]:
        partitions = (
            (
                self.function_flags,
                FUNCTION_SWITCHES[0],
                ".text",
                (LIVE_FUNCTION, DEAD_FUNCTION, PROBE),
            ),
            (self.data_flags, DATA_SWITCHES[0], ".data", (LIVE_DATA, DEAD_DATA)),
        )
        return {
            symbol: f"{section}.{symbol}" if flags[-1:] == (positive,) else section
            for flags, positive, section, symbols in partitions
            for symbol in symbols
        }

    @property
    def removed_symbols(self) -> tuple[str, ...]:
        if self.gc_flags[-1:] != (GC_SWITCHES[0],):
            return ()
        explicit_roots = {root.symbol for root in self.roots}
        sections = self.object_sections
        return tuple(
            symbol
            for symbol in (DEAD_FUNCTION, DEAD_DATA)
            if symbol not in explicit_roots and sections[symbol].endswith(f".{symbol}")
        )


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        switch_orders(FUNCTION_SWITCHES),
        switch_orders(DATA_SWITCHES),
        switch_orders(GC_SWITCHES),
        ROOT_ORDERS,
    )
)


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve per-symbol placement and the sections discarded at link time."""
    selected: dict[tuple[tuple[str, ...], tuple[str, ...]], Profile] = {}
    return {
        profile: selected.setdefault(
            (tuple(profile.object_sections.values()), profile.removed_symbols), profile
        )
        for profile in PROFILES
    }
