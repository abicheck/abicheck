"""Bound GCC stack-canary selection, size thresholds and diagnostic precedence."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

REGULAR = "-fstack-protector"
STRONG = "-fstack-protector-strong"
ALL = "-fstack-protector-all"
EXPLICIT = "-fstack-protector-explicit"
DISABLED = "-fno-stack-protector"
MODES = (REGULAR, STRONG, ALL, EXPLICIT)
REJECTED_NEGATIVES = {f"-fno-{flag[2:]}": flag for flag in (STRONG, ALL, EXPLICIT)}
THRESHOLD = "--param=ssp-buffer-size="
WARN = "-Wstack-protector"
NO_WARN = "-Wno-stack-protector"
ERROR = "-Werror=stack-protector"
NO_ERROR = "-Wno-error=stack-protector"
ERROR_ALL = "-Werror"
NO_ERROR_ALL = "-Wno-error"
QUIET = "-w"
FIXED_ARRAYS = (("fixed_seven", 7), ("fixed_eight", 8))
DYNAMIC = "dynamic_buffer"
REQUESTED = "requested_protection"
UNPROTECTED = "excluded_protection"
FUNCTIONS = (
    "touch",
    "plain_scalar",
    "escaped_scalar",
    *(name for name, _ in FIXED_ARRAYS),
    DYNAMIC,
    REQUESTED,
    UNPROTECTED,
)
EXPORTS = FUNCTIONS[1:]
VALID_THRESHOLDS = range(1, 65537)
VLA_WARNING = "stack protector not protecting local variables: variable length buffer"


@dataclass(frozen=True)
class Profile:
    flags: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    @property
    def mode(self) -> str:
        return next(
            (flag for flag in reversed(self.flags) if flag in (*MODES, DISABLED)),
            DISABLED,
        )

    @property
    def threshold(self) -> int:
        return next(
            (
                int(flag[len(THRESHOLD) :])
                for flag in reversed(self.flags)
                if flag.startswith(THRESHOLD)
            ),
            8,
        )

    @property
    def warning_enabled(self) -> bool:
        return next(
            (
                flag != NO_WARN
                for flag in reversed(self.flags)
                if flag in (WARN, NO_WARN, ERROR)
            ),
            False,
        )

    @property
    def global_errors(self) -> bool:
        return next(
            (
                flag == ERROR_ALL
                for flag in reversed(self.flags)
                if flag in (ERROR_ALL, NO_ERROR_ALL)
            ),
            False,
        )

    @property
    def promote_warning(self) -> bool:
        return next(
            (
                flag == ERROR
                for flag in reversed(self.flags)
                if flag in (ERROR, NO_ERROR)
            ),
            self.global_errors,
        )

    @property
    def protected_functions(self) -> tuple[str, ...]:
        if self.mode == DISABLED:
            return ()
        if self.mode == EXPLICIT:
            return (REQUESTED,)
        if self.mode == ALL:
            return tuple(name for name in FUNCTIONS if name != UNPROTECTED)
        fixed = (
            name
            for name, size in FIXED_ARRAYS
            if self.mode == STRONG or size >= self.threshold
        )
        escaped = ("escaped_scalar",) if self.mode == STRONG else ()
        return (*escaped, *fixed, DYNAMIC, REQUESTED)

    @property
    def diagnostic_messages(self) -> tuple[tuple[str, str], ...]:
        if not self.warning_enabled or QUIET in self.flags or self.mode == DISABLED:
            return ()
        fixed = (
            (
                name,
                "stack protector not protecting function: all local arrays "
                f"are less than {self.threshold} bytes long",
            )
            for name, size in FIXED_ARRAYS
            if self.mode == REGULAR and size < self.threshold
        )
        return (*fixed, (DYNAMIC, VLA_WARNING))

    @property
    def rejected(self) -> bool:
        return bool(self.diagnostic_messages) and self.promote_warning

    @property
    def diagnostics_summary(self) -> str:
        if not self.rejected:
            return ""
        quantifier = "all" if self.global_errors else "some"
        return f"cc1: {quantifier} warnings being treated as errors"

    @property
    def artifact_key(self) -> tuple[object, ...]:
        return (1,) if self.rejected else (0, self.protected_functions)

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (
            *self.artifact_key,
            self.mode,
            self.threshold,
            self.warning_enabled,
            self.diagnostic_messages,
            self.diagnostics_summary,
        )


_MODE_SELECTORS = (DISABLED, *MODES)
_WARNING_SELECTORS = (WARN, NO_WARN, ERROR, NO_ERROR, ERROR_ALL, NO_ERROR_ALL, QUIET)
_MODE_CHOICES = ((), *((flag,) for flag in _MODE_SELECTORS))
_WARNING_CHOICES = ((), *((flag,) for flag in _WARNING_SELECTORS))
_THRESHOLD_CHOICES = ((), *((f"{THRESHOLD}{n}",) for n in (1, 6, 7, 8, 9, 10, 65536)))
_WARNING_TRIPLES = (
    (WARN, ERROR_ALL, NO_ERROR),
    (NO_ERROR, ERROR_ALL, WARN),
    (ERROR_ALL, ERROR, NO_ERROR_ALL),
    (ERROR_ALL, NO_ERROR_ALL, WARN),
    (ERROR, WARN, QUIET),
    (QUIET, ERROR, WARN),
)
# Exercise each threshold boundary and endpoint, every ordered mode pair,
# and every ordered diagnostic pair in the contexts specified below.
PROFILES = tuple(
    dict.fromkeys(
        Profile((*mode, *threshold, *warning))
        for mode, threshold, warning in (
            *product(_MODE_CHOICES, _THRESHOLD_CHOICES, _WARNING_CHOICES),
            *product(_MODE_CHOICES, ((),), permutations(_WARNING_SELECTORS, 2)),
            *product(
                permutations(_MODE_SELECTORS, 2),
                ((), (f"{THRESHOLD}7",), (f"{THRESHOLD}9",)),
                _WARNING_CHOICES,
            ),
            *product(
                _MODE_CHOICES,
                (
                    (f"{THRESHOLD}{first}", f"{THRESHOLD}{last}")
                    for values in ((1, 65536), (7, 8), (8, 9))
                    for first, last in permutations(values)
                ),
                ((), (WARN,), (ERROR,)),
            ),
            *product(_MODE_CHOICES, ((),), _WARNING_TRIPLES),
        )
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    groups: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = groups.setdefault(key, profile)
    return result
