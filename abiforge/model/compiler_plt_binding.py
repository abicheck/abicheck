"""Bounded x86-64 GCC call indirection and GNU linker binding options."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

Flags = tuple[str, ...]
COMPILER_OPTIONS = ("-fplt", "-fno-plt")
FORWARDING_FORMS = {
    "wl-now": ("-Wl,-z,now",),
    "wl-lazy": ("-Wl,-z,lazy",),
    "xlinker-now": ("-Xlinker", "-z", "-Xlinker", "now"),
    "xlinker-lazy": ("-Xlinker", "-z", "-Xlinker", "lazy"),
}
COMPILE_ORDERS = tuple(
    order
    for size in range(len(COMPILER_OPTIONS) + 1)
    for order in permutations(COMPILER_OPTIONS, size)
)
LINK_ORDERS = tuple(
    order
    for size in range(len(FORWARDING_FORMS) + 1)
    for order in permutations(FORWARDING_FORMS, size)
)


@dataclass(frozen=True)
class Profile:
    compile_flags: Flags
    forwarding_forms: Flags

    @property
    def name(self) -> str:
        codegen = (
            "+".join(flag.removeprefix("-") for flag in self.compile_flags) or "default"
        )
        return f"{codegen}--{'+'.join(self.forwarding_forms) or 'default'}"

    @property
    def uses_plt(self) -> bool:
        return not self.compile_flags or self.compile_flags[-1] == "-fplt"

    @property
    def binds_now(self) -> bool:
        return bool(
            self.forwarding_forms and self.forwarding_forms[-1].endswith("-now")
        )

    @property
    def link_argv(self) -> Flags:
        return tuple(
            word for form in self.forwarding_forms for word in FORWARDING_FORMS[form]
        )

    @property
    def flags(self) -> Flags:
        forwarded = (
            arg
            for form in self.forwarding_forms
            for arg in FORWARDING_FORMS[form]
            if arg.startswith(("-Wl,", "-Xlinker"))
        )
        return (*self.compile_flags, *dict.fromkeys(forwarded))


PROFILES = tuple(Profile(c, link) for c, link in product(COMPILE_ORDERS, LINK_ORDERS))


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve object call indirection and linked binding policy separately."""
    selected: dict[tuple[bool, bool], Profile] = {}
    return {p: selected.setdefault((p.uses_plt, p.binds_now), p) for p in PROFILES}
