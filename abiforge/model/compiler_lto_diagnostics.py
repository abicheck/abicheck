"""Bound GCC LTO reports and diagnostics for a cross-unit type mismatch."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

REPORT = "-flto-report"
NO_REPORT = "-fno-lto-report"
REPORT_WPA = "-flto-report-wpa"
NO_REPORT_WPA = "-fno-lto-report-wpa"
ODR_MERGING = "-flto-odr-type-merging"
NO_ODR_MERGING = "-fno-lto-odr-type-merging"
WARN = "-Wlto-type-mismatch"
NO_WARN = "-Wno-lto-type-mismatch"
ERROR = "-Werror=lto-type-mismatch"
NO_ERROR = "-Wno-error=lto-type-mismatch"


def _orders(*options: str) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


REPORT_ORDERS = _orders(REPORT, NO_REPORT)
WPA_ORDERS = _orders(REPORT_WPA, NO_REPORT_WPA)
WARNING_ORDERS = _orders(WARN, NO_WARN, ERROR, NO_ERROR)
ODR_ORDERS = _orders(ODR_MERGING, NO_ODR_MERGING)


@dataclass(frozen=True)
class Profile:
    mismatch: bool
    report: tuple[str, ...]
    wpa: tuple[str, ...]
    warnings: tuple[str, ...]
    odr: tuple[str, ...]

    @property
    def name(self) -> str:
        orders = (self.report, self.wpa, self.warnings, self.odr)
        context = "mismatch" if self.mismatch else "matching"
        return "--".join((context, *("+".join(order) or "default" for order in orders)))

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.report, *self.wpa, *self.warnings, *self.odr)

    @property
    def severity(self) -> str:
        enablement = tuple(
            flag for flag in self.warnings if flag in (WARN, NO_WARN, ERROR)
        )
        if not self.mismatch or enablement[-1:] == (NO_WARN,):
            return "quiet"
        promotion = tuple(flag for flag in self.warnings if flag in (ERROR, NO_ERROR))
        return "error" if promotion[-1:] == (ERROR,) else "warning"

    @property
    def report_phases(self) -> tuple[str, ...]:
        full = self.report[-1:] == (REPORT,)
        if not full and self.wpa[-1:] != (REPORT_WPA,):
            return ()
        return ("WPA", "LTRANS") if full and self.severity != "error" else ("WPA",)


PROFILES = tuple(
    Profile(*args)
    for args in product(
        (False, True), REPORT_ORDERS, WPA_ORDERS, WARNING_ORDERS, ODR_ORDERS
    )
)


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve both inputs, severity, and reports from the phases that ran."""
    selected: dict[tuple[bool, str, tuple[str, ...]], Profile] = {}
    return {
        profile: selected.setdefault(
            (profile.mismatch, profile.severity, profile.report_phases), profile
        )
        for profile in PROFILES
    }
