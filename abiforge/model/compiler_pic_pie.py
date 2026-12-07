"""Bounded GCC x86-64 PIC/PIE code generation and output-mode selection."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

PositionFlags = tuple[str, ...]
CODEGEN_FLAGS = ("-fpic", "-fPIC", "-fpie", "-fPIE", "-fno-pic", "-fno-pie")
LINK_FLAGS = ("-shared", "-pie", "-no-pie")
CODEGEN_ORDERS = tuple(
    order for size in range(3) for order in permutations(CODEGEN_FLAGS, size)
)
LINK_ORDERS = tuple(
    order
    for size in range(len(LINK_FLAGS) + 1)
    for order in permutations(LINK_FLAGS, size)
)


@dataclass(frozen=True)
class Codegen:
    pic: int
    pie: int

    @property
    def uses_got(self) -> bool:
        return bool(self.pic) and not self.pie


_EFFECTS = {
    "-fpic": Codegen(1, 0),
    "-fPIC": Codegen(2, 0),
    "-fpie": Codegen(1, 1),
    "-fPIE": Codegen(2, 2),
    "-fno-pic": Codegen(0, 0),
    "-fno-pie": Codegen(0, 0),
}


def name(flags: PositionFlags) -> str:
    return "+".join(flag.removeprefix("-") for flag in flags) or "default"


def codegen(flags: PositionFlags) -> Codegen:
    return _EFFECTS[flags[-1]] if flags else _EFFECTS["-fPIE"]


@dataclass(frozen=True)
class Profile:
    compile_flags: PositionFlags
    link_flags: PositionFlags

    @property
    def name(self) -> str:
        return f"{name(self.compile_flags)}--{name(self.link_flags)}"

    @property
    def mode(self) -> str:
        return self.link_flags[-1] if self.link_flags else "-pie"

    @property
    def flags(self) -> PositionFlags:
        return (*self.compile_flags, *self.link_flags)


PROFILES = tuple(Profile(c, link) for c, link in product(CODEGEN_ORDERS, LINK_ORDERS))


def minimum_cover() -> dict[Profile, Profile]:
    """Keep one command per pair of compiler state and final link mode."""
    selected: dict[tuple[Codegen, str], Profile] = {}
    return {
        p: selected.setdefault((codegen(p.compile_flags), p.mode), p) for p in PROFILES
    }
