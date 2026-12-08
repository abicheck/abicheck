"""Bound GCC x86 machine selectors and address-mode interactions."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import combinations, permutations, product

from abiforge.model.compiler_multilib import MODES

MACHINE_OPTIONS = ("-m16", *MODES)
ADDRESS_OPTIONS = ("-maddress-mode=short", "-maddress-mode=long")
ELF_MODES = {"-m16": MODES["-m32"], **MODES}


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


def _interleave(
    machines: tuple[str, ...], widths: tuple[str, ...]
) -> Iterator[tuple[str, ...]]:
    length = len(machines) + len(widths)
    for slots in combinations(range(length), len(machines)):
        machine, width = iter(machines), iter(widths)
        yield tuple(next(machine) if i in slots else next(width) for i in range(length))


@dataclass(frozen=True)
class Profile:
    compiler: tuple[str, ...]
    linker: str

    @property
    def name(self) -> str:
        return ("+".join(self.compiler) or "default") + "/" + self.linker

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.compiler, self.linker)

    @property
    def machine(self) -> str:
        return next(
            (flag for flag in reversed(self.compiler) if flag in MACHINE_OPTIONS),
            "-m64",
        )

    @property
    def address_mode(self) -> str:
        for flag in reversed(self.compiler):
            if flag in ADDRESS_OPTIONS:
                return flag.split("=")[1]
        return "long" if self.machine == "-m64" else "short"

    @property
    def rejection(self) -> str | None:
        width = self.address_mode
        bits = ELF_MODES[self.machine].bits
        if self.machine != "-mx32" and (bits == 64) != (width == "long"):
            return f"cc1: error: address mode '{width}' not supported in the {bits} bit mode"
        return None

    @property
    def link_accepted(self) -> bool:
        return (
            self.rejection is None and ELF_MODES[self.machine] == ELF_MODES[self.linker]
        )

    @property
    def table_relocation(self) -> str:
        if self.machine == "-m16":
            return "R_386_GOT32"
        if self.machine == "-m32":
            return "R_386_GOT32X"
        return (
            "R_X86_64_REX_GOTPCRELX"
            if self.address_mode == "long"
            else "R_X86_64_GOTPCRELX"
        )


PROFILES = tuple(
    Profile(flags, linker)
    for machines, widths in product(_orders(MACHINE_OPTIONS), _orders(ADDRESS_OPTIONS))
    for flags in _interleave(machines, widths)
    for linker in MACHINE_OPTIONS
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key: tuple[object, ...]
        if artifacts_only and profile.rejection:
            # No object exists and the attempted link phase is outside this projection.
            key = (profile.rejection,)
        else:
            key = (profile.machine, profile.address_mode, ELF_MODES[profile.linker])
        result[profile] = selected.setdefault(key, profile)
    return result
