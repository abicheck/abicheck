"""Bound GCC CTF, BTF, CodeView and DWARF debug format interactions."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

GCC_VERSION = "14.2.0"
CTF_OPTIONS = ("-gctf", "-gctf0", "-gctf1", "-gctf2", "-gctf3")
BTF = "-gbtf"
CODEVIEW = "-gcodeview"
DEBUG_OPTIONS = ("-gdwarf-4", "-gdwarf-5", "-g0")


@dataclass(frozen=True)
class Profile:
    language: str
    flags: tuple[str, ...]

    @property
    def name(self) -> str:
        return self.language + "--" + ("+".join(self.flags) or "default")

    @property
    def frontend(self) -> str:
        return "cc1" if self.language == "c" else "cc1plus"

    @property
    def dialect(self) -> str:
        return "c17" if self.language == "c" else "c++17"

    @property
    def conflict(self) -> str | None:
        alternate = [flag for flag in self.flags if flag == BTF or flag in CTF_OPTIONS]
        if len(alternate) == 2 and BTF in alternate:
            return "btf" if alternate[-1] == BTF else "ctf"
        return None

    @property
    def ctf_requested(self) -> bool:
        settings = [flag for flag in self.flags if flag in CTF_OPTIONS]
        return bool(settings and settings[-1] != "-gctf0")

    @property
    def ctf_note(self) -> bool:
        return self.ctf_requested and self.language == "c++"

    @property
    def alternate_format(self) -> str | None:
        if self.language == "c++":
            return None
        if self.ctf_requested:
            return "ctf"
        if BTF in self.flags and "-g0" not in self.flags[self.flags.index(BTF) + 1 :]:
            return "btf"
        return None

    @property
    def compiler_dwarf_version(self) -> int:
        return 4 if DEBUG_OPTIONS[0] in self.flags else 5

    @property
    def dwarf_mode(self) -> str | None:
        if any(option in self.flags for option in DEBUG_OPTIONS[:2]):
            return "full"
        if "-g0" not in self.flags:
            return None
        after_zero = self.flags[self.flags.index("-g0") + 1 :]
        if any(
            flag == BTF or flag in CTF_OPTIONS and flag != "-gctf0"
            for flag in after_zero
        ):
            return "full"
        if self.alternate_format == "ctf":
            return "line-only"
        return None


def _ordered_flags() -> tuple[tuple[str, ...], ...]:
    selectors = (*CTF_OPTIONS, BTF, CODEVIEW)
    alternate_orders = (
        (),
        *((flag,) for flag in selectors),
        *permutations(selectors, 2),
    )
    return tuple(
        flags
        for order in alternate_orders
        for flags in (
            order,
            *(
                order[:index] + (option,) + order[index:]
                for option in DEBUG_OPTIONS
                for index in range(len(order) + 1)
            ),
        )
    )


PROFILES = tuple(
    Profile(language, flags) for language in ("c", "c++") for flags in _ordered_flags()
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        if profile.conflict:
            key: tuple[object, ...] = ("rejected", profile.conflict)
        else:
            mode = profile.dwarf_mode
            key = (profile.alternate_format, mode)
            if mode:
                # A typed compilation unit records the source language.
                key += (profile.language, profile.compiler_dwarf_version)
            if not artifacts_only:
                key += (
                    profile.frontend,
                    profile.compiler_dwarf_version,
                    profile.ctf_note,
                )
        cover[profile] = selected.setdefault(key, profile)
    return cover
