"""GCC x86-64 calling convention and outgoing argument frame options."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class MachineProfile:
    abi: str
    accumulate: bool = True
    optimization: str = "O0"

    @property
    def name(self) -> str:
        return f"{self.abi}-stack{int(self.accumulate)}-{self.optimization}"

    def flags(self) -> tuple[str, ...]:
        frame = (
            "-maccumulate-outgoing-args"
            if self.accumulate
            else "-mno-accumulate-outgoing-args"
        )
        return f"-mabi={self.abi}", frame, f"-{self.optimization}"

    def register_result(self) -> int:
        # The frozen caller sets edi/esi/edx/ecx/r8d/r9d to 1/2/3/4/5/6.
        # SysV selects edi, esi, edx, ecx. MS selects ecx, edx, r8d, r9d.
        return {"sysv": 1234, "ms": 4356}[self.abi]


PROFILES = tuple(
    MachineProfile(abi, accumulate, opt)
    for abi, accumulate, opt in product(("sysv", "ms"), (True, False), ("O0", "O2"))
)
BASELINE = MachineProfile("sysv")


def minimum_cover(*, runtime_only: bool) -> dict[MachineProfile, MachineProfile]:
    # Build-data findings also name the outgoing-frame option and the optimization
    # level, so every profile has its own joint observation.
    return {
        profile: MachineProfile(profile.abi) if runtime_only else profile
        for profile in PROFILES
    }
