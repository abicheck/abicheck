"""Bound ordered Linux x86 GCC data-model options at both build stages."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product


@dataclass(frozen=True)
class Mode:
    bits: int
    machine: str
    linker_emulation: str
    linker_architecture: str
    record_size: int

    @property
    def word_bytes(self) -> int:
        return self.bits // 8

    def field_offsets(self, *, swapped: bool) -> dict[str, int]:
        return {
            "tag": self.word_bytes if swapped else 0,
            "extent": 0 if swapped else self.word_bytes,
            "wide": 2 * self.word_bytes,
            "payload": 2 * self.word_bytes + 8,
        }


MODES = {
    "-m32": Mode(32, "EM_386", "elf_i386", "i386", 20),
    "-m64": Mode(64, "EM_X86_64", "elf_x86_64", "i386:x86-64", 32),
    "-mx32": Mode(32, "EM_X86_64", "elf32_x86_64", "i386:x64-32", 24),
}
MODE_ORDERS = tuple(
    flags for length in range(len(MODES) + 1) for flags in permutations(MODES, length)
)


@dataclass(frozen=True)
class Profile:
    language: str
    compile_flags: tuple[str, ...]
    link_flags: tuple[str, ...]

    @property
    def name(self) -> str:
        compiler = ",".join(self.compile_flags) or "default"
        linker = ",".join(self.link_flags) or "default"
        return f"{self.language}/{compiler}/{linker}"

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.compile_flags, *self.link_flags)

    @property
    def compile_mode(self) -> str:
        return self.compile_flags[-1] if self.compile_flags else "-m64"

    @property
    def link_mode(self) -> str:
        return self.link_flags[-1] if self.link_flags else "-m64"

    @property
    def link_accepted(self) -> bool:
        return self.compile_mode == self.link_mode


PROFILES = tuple(
    Profile(*parts) for parts in product(("c", "c++"), MODE_ORDERS, MODE_ORDERS)
)


def minimum_cover() -> dict[Profile, Profile]:
    representatives: dict[tuple[str, str, str], Profile] = {}
    return {
        profile: representatives.setdefault(
            (profile.language, profile.compile_mode, profile.link_mode), profile
        )
        for profile in PROFILES
    }
