"""Bounded GCC include paths with a directory declared in two search classes."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

NORMAL = "-Inormal"
SYSTEM_AS_USER = "-Isystem"
SYSTEM = "-isystem"
QUOTE = "-iquote"
AFTER = "-idirafter"
_OPTIONS = (NORMAL, SYSTEM_AS_USER, SYSTEM, QUOTE, AFTER)
_USER_DIRECTORIES = {NORMAL: "normal", SYSTEM_AS_USER: "system"}

Profile = tuple[str, ...]


@dataclass(frozen=True)
class Context:
    name: str
    quoted: bool
    local: bool


CONTEXTS = (
    Context("angle", quoted=False, local=True),
    Context("quote", quoted=True, local=False),
    Context("quote-local", quoted=True, local=True),
)
PROFILES = tuple(
    order for size in range(len(_OPTIONS) + 1) for order in permutations(_OPTIONS, size)
)


@dataclass(frozen=True)
class Selection:
    directory: str
    system: bool = False


def name(profile: Profile) -> str:
    return "+".join(flag.removeprefix("-") for flag in profile) or "default"


def select(profile: Profile, context: Context) -> Selection | None:
    if context.quoted:
        if context.local:
            return Selection("src")
        if QUOTE in profile:
            return Selection("quote")
    for flag in profile:
        if flag in _USER_DIRECTORIES:
            if flag == SYSTEM_AS_USER and SYSTEM in profile:
                continue
            return Selection(_USER_DIRECTORIES[flag])
    if SYSTEM in profile:
        return Selection("system", system=True)
    if AFTER in profile:
        return Selection("after", system=True)
    return None


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve both the selected path and its dependency class in each context."""
    selected: dict[tuple[Selection | None, ...], Profile] = {}
    return {
        p: selected.setdefault(tuple(select(p, context) for context in CONTEXTS), p)
        for p in PROFILES
    }
