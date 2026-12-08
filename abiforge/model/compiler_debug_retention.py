"""Bound GCC's unused-debug and class-debug emission controls."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

TYPE_OPTIONS = ("-feliminate-unused-debug-types", "-fno-eliminate-unused-debug-types")
SYMBOL_OPTIONS = (
    "-feliminate-unused-debug-symbols",
    "-fno-eliminate-unused-debug-symbols",
)
CLASS_OPTIONS = ("-femit-class-debug-always", "-fno-emit-class-debug-always")


def _orders(options: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options))


@dataclass(frozen=True)
class Profile:
    optimization: str
    version: int
    type_options: tuple[str, ...]
    symbol_options: tuple[str, ...]
    class_options: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            self.optimization,
            f"-gdwarf-{self.version}",
            *self.type_options,
            *self.symbol_options,
            *self.class_options,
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
                        self.type_options,
                        self.symbol_options,
                        self.class_options,
                    )
                ),
            )
        )

    @property
    def retain_types(self) -> bool:
        return self.type_options[-1:] == (TYPE_OPTIONS[1],)

    @property
    def retain_symbols(self) -> bool:
        return self.symbol_options[-1:] == (SYMBOL_OPTIONS[1],)

    @property
    def emit_class(self) -> bool:
        return self.class_options[-1:] == (CLASS_OPTIONS[0],)


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        ("-O0", "-O2"),
        (4, 5),
        _orders(TYPE_OPTIONS),
        _orders(SYMBOL_OPTIONS),
        _orders(CLASS_OPTIONS),
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[str, int, bool, bool, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.optimization,
                profile.version,
                profile.retain_types,
                profile.emit_class,
                profile.retain_symbols and not artifacts_only,
            ),
            profile,
        )
        for profile in PROFILES
    }
