"""Bound GCC aggregate debug policies and their ordered overrides."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from itertools import permutations, product

_PREFIX = "-femit-struct-debug-"
_USAGES = ("dfn", "dir", "ind")
_KINDS = ("ord", "gen")


class FileScope(IntEnum):
    NONE = 0
    BASE = 1
    SYS = 2
    ANY = 3


@dataclass(frozen=True)
class Clause:
    usage: str | None
    kind: str | None
    scope: FileScope

    @property
    def spelling(self) -> str:
        return ":".join(
            part for part in (self.usage, self.kind, self.scope.name.lower()) if part
        )


@dataclass(frozen=True)
class Option:
    spelling: str
    clauses: tuple[Clause, ...]


def _detailed(*clauses: Clause) -> Option:
    return Option(
        "detailed=" + ",".join(clause.spelling for clause in clauses), clauses
    )


_ALL_CLAUSES = tuple(
    Clause(*parts) for parts in product((None, *_USAGES), (None, *_KINDS), FileScope)
)
_GLOBAL = tuple(
    clause for clause in _ALL_CLAUSES if clause.usage is None and clause.kind is None
)
_SCOPED = tuple(clause for clause in _ALL_CLAUSES if clause not in _GLOBAL)
_PRESETS = (
    Option("baseonly", (Clause(None, None, FileScope.BASE),)),
    Option(
        "reduced",
        (
            Clause("dir", "ord", FileScope.SYS),
            Clause("dir", "gen", FileScope.ANY),
            Clause("ind", None, FileScope.BASE),
        ),
    ),
)


@dataclass(frozen=True)
class Policy:
    direct: tuple[FileScope, FileScope]
    indirect: tuple[FileScope, FileScope]
    diagnostic_count: int

    @property
    def accepted(self) -> bool:
        return self.diagnostic_count == 0


@dataclass(frozen=True)
class Profile:
    options: tuple[Option, ...]

    @property
    def name(self) -> str:
        return "--".join(option.spelling for option in self.options) or "default"

    @property
    def directory(self) -> str:
        return self.name.replace(":", "_")

    @property
    def flags(self) -> tuple[str, ...]:
        return tuple(_PREFIX + option.spelling for option in self.options)

    @property
    def policy(self) -> Policy:
        state = {
            (usage, kind): FileScope.ANY for usage, kind in product(_USAGES, _KINDS)
        }
        errors = 0
        for option in self.options:
            for clause in option.clauses:
                usages = (clause.usage,) if clause.usage is not None else _USAGES
                kinds = (clause.kind,) if clause.kind is not None else _KINDS
                for usage, kind in product(usages, kinds):
                    state[(usage, kind)] = clause.scope
            if any(state[("dir", kind)] < state[("ind", kind)] for kind in _KINDS):
                errors += 1
        return Policy(
            (state[("dir", "ord")], state[("dir", "gen")]),
            (state[("ind", "ord")], state[("ind", "gen")]),
            errors,
        )


def _ordered_profiles() -> tuple[Profile, ...]:
    singles = (*_PRESETS, *map(_detailed, _ALL_CLAUSES))
    profiles = [Profile(()), *(Profile((option,)) for option in singles)]
    for broad, scoped in product(_GLOBAL, _SCOPED):
        for first, second in permutations((broad, scoped)):
            profiles.append(Profile((_detailed(first, second),)))
            profiles.append(Profile((_detailed(first), _detailed(second))))
    for preset, clause in product(_PRESETS, _ALL_CLAUSES):
        profiles.extend(
            Profile(flags) for flags in permutations((preset, _detailed(clause)))
        )
    profiles.extend(Profile(flags) for flags in permutations(_PRESETS))
    return tuple(profiles)


PROFILES = _ordered_profiles()


def minimum_cover() -> dict[Profile, Profile]:
    """Keep each observable direct policy or compiler refusal."""
    selected: dict[tuple[FileScope, FileScope] | int, Profile] = {}
    cover = {}
    for profile in PROFILES:
        policy = profile.policy
        key = policy.direct if policy.accepted else policy.diagnostic_count
        cover[profile] = selected.setdefault(key, profile)
    return cover
