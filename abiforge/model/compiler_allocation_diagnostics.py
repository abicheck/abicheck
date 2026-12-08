"""Bound GCC aligned-new and sized-deallocation diagnostics and promotion."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_allocation import NO_SIZED, SIZED_ORDERS

_WARNING = "-Waligned-new"
_SIZED_WARNING = "-Wsized-deallocation"
_ENABLE = "-Werror="
_DISABLE = "-Wno-error="
_LEVELS = ("none", "global", "all")
_ALIGN_OPTIONS = {
    _WARNING: "global",
    "-Wno-aligned-new": "none",
    **{f"{_WARNING}={level}": level for level in _LEVELS},
    **{f"{_ENABLE}aligned-new={level}": level for level in _LEVELS},
}
_ALIGN_PROMOTE = tuple(f"{_ENABLE}aligned-new={level}" for level in _LEVELS)
_ALIGN_DEMOTE = f"{_DISABLE}aligned-new="
_SIZED_PROMOTE = "-Werror=sized-deallocation"
_SIZED_DEMOTE = "-Wno-error=sized-deallocation"
_NO_SIZED_WARNING = "-Wno-sized-deallocation"
_GLOBAL_PROMOTION = ("-Werror", "-Wno-error")
_ALIGNMENT_OPTIONS = ("-fno-aligned-new", "-faligned-new=16", "-faligned-new=64")
_DEFINITIONS = ("neither", "ordinary", "sized", "both")


def _orders(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


ALIGN_ORDERS = _orders((*_ALIGN_OPTIONS, _ALIGN_DEMOTE, *_GLOBAL_PROMOTION))
SIZE_ORDERS = _orders(
    (
        _SIZED_WARNING,
        _NO_SIZED_WARNING,
        _SIZED_PROMOTE,
        _SIZED_DEMOTE,
        *_GLOBAL_PROMOTION,
    )
)


def _severity(options: tuple[str, ...], promote: tuple[str, ...], demote: str) -> str:
    specific = tuple(flag for flag in options if flag in (*promote, demote))
    if specific:
        return "error" if specific[-1] in promote else "warning"
    return "error" if general_promotion(options) else "warning"


def general_promotion(options: tuple[str, ...]) -> bool:
    general = tuple(flag for flag in options if flag in _GLOBAL_PROMOTION)
    return general[-1:] == ("-Werror",)


@dataclass(frozen=True)
class AlignedProfile:
    alignment: str
    options: tuple[str, ...]

    @property
    def name(self) -> str:
        return f"aligned--{self.alignment}--{'+'.join(self.options) or 'default'}"

    @property
    def code_flags(self) -> tuple[str, ...]:
        return (self.alignment,)

    @property
    def warning_flags(self) -> tuple[str, ...]:
        return self.options

    @property
    def definitions(self) -> str:
        return "neither"

    @property
    def diagnostics(self) -> tuple[tuple[str, str], ...]:
        modes = tuple(
            _ALIGN_OPTIONS[flag] for flag in self.options if flag in _ALIGN_OPTIONS
        )
        level = modes[-1] if modes else "none"
        subjects = []
        if self.alignment != "-faligned-new=16" and level in ("global", "all"):
            subjects.append("Item")
        if level == "all":
            subjects.append("Owned")
        severity = _severity(self.options, _ALIGN_PROMOTE, _ALIGN_DEMOTE)
        return tuple((severity, subject) for subject in subjects)

    @property
    def client_exit(self) -> int:
        return 24 if self.alignment == "-faligned-new=16" else 12


@dataclass(frozen=True)
class SizedProfile:
    definitions: str
    sized_flags: tuple[str, ...]
    options: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            (
                "sized",
                self.definitions,
                "+".join(self.sized_flags) or "default",
                "+".join(self.options) or "default",
            )
        )

    @property
    def code_flags(self) -> tuple[str, ...]:
        return ("-fno-aligned-new", *self.sized_flags)

    @property
    def warning_flags(self) -> tuple[str, ...]:
        return self.options

    @property
    def uses_sized(self) -> bool:
        return self.sized_flags[-1:] != (NO_SIZED,)

    @property
    def diagnostics(self) -> tuple[tuple[str, str], ...]:
        enablers = tuple(
            flag
            for flag in self.options
            if flag in (_SIZED_WARNING, _SIZED_PROMOTE, _NO_SIZED_WARNING)
        )
        if (
            not self.uses_sized
            or enablers[-1:] in ((), (_NO_SIZED_WARNING,))
            or self.definitions in ("neither", "both")
        ):
            return ()
        subject = (
            "void*, long unsigned int" if self.definitions == "ordinary" else "void*"
        )
        return ((_severity(self.options, (_SIZED_PROMOTE,), _SIZED_DEMOTE), subject),)

    @property
    def client_exit(self) -> int:
        selected = "sized" if self.uses_sized else "ordinary"
        bound_locally = self.definitions in (selected, "both")
        return (15 if bound_locally else 11) + int(self.uses_sized)


Profile = AlignedProfile | SizedProfile
PROFILES: tuple[Profile, ...] = (
    *(AlignedProfile(*args) for args in product(_ALIGNMENT_OPTIONS, ALIGN_ORDERS)),
    *(SizedProfile(*args) for args in product(_DEFINITIONS, SIZED_ORDERS, SIZE_ORDERS)),
)


def minimum_cover(*, exact: bool = True) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover: dict[Profile, Profile] = {}
    for profile in PROFILES:
        diagnostics = profile.diagnostics
        rejected = bool(diagnostics and diagnostics[0][0] == "error")
        key: tuple[object, ...]
        if rejected:
            key = (diagnostics,)
        else:
            if isinstance(profile, AlignedProfile):
                aligned, sized = profile.client_exit == 24, True
            else:
                aligned, sized = False, profile.uses_sized
            key = (diagnostics, profile.definitions, aligned, sized)
        if exact:
            hint = (
                isinstance(profile, AlignedProfile)
                and profile.alignment == "-fno-aligned-new"
                and bool(diagnostics)
            )
            key = (*key, hint, rejected and general_promotion(profile.warning_flags))
        cover[profile] = selected.setdefault(key, profile)
    return cover
