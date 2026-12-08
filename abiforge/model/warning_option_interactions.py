"""GCC warning enablement and promotion for one unused parameter."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class WarningProfile:
    enabled: bool
    global_error: bool
    specific: str = "none"
    specific_last: bool = False

    @property
    def name(self) -> str:
        order = "last" if self.specific_last else "first"
        return f"warn{int(self.enabled)}-error{int(self.global_error)}-{self.specific}-{order}"

    def flags(self) -> tuple[str, ...]:
        switches = (
            "-Wunused-parameter" if self.enabled else "-Wno-unused-parameter",
            "-Werror" if self.global_error else "-Wno-error",
        )
        if self.specific == "none":
            return switches
        specific = f"-W{self.specific}=unused-parameter"
        return (*switches, specific) if self.specific_last else (specific, *switches)

    def diagnostic(self) -> str | None:
        # The specific error switch also enables its warning. A subsequent
        # warning toggle can override that enablement at equal specificity.
        enabled = self.enabled or (self.specific == "error" and self.specific_last)
        if not enabled:
            return None
        promoted = self.specific == "error" or (
            self.specific == "none" and self.global_error
        )
        return "error" if promoted else "warning"


PROFILES = tuple(
    WarningProfile(enabled, error, specific, last)
    for enabled, error in product((False, True), repeat=2)
    for specific, last in (
        ("none", False),
        ("error", False),
        ("error", True),
        ("no-error", False),
        ("no-error", True),
    )
)
REPRESENTATIVES = (
    WarningProfile(False, False, "error"),
    WarningProfile(True, True, "no-error"),
    WarningProfile(False, False, "error", True),
)


def minimum_cover() -> dict[WarningProfile, WarningProfile]:
    by_diagnostic = {profile.diagnostic(): profile for profile in REPRESENTATIVES}
    if len(by_diagnostic) != len(REPRESENTATIVES) or set(by_diagnostic) != {
        p.diagnostic() for p in PROFILES
    }:
        raise ValueError("each distinct diagnostic needs a representative profile")
    return {profile: by_diagnostic[profile.diagnostic()] for profile in PROFILES}
