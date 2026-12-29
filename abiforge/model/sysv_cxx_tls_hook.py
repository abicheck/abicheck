# SPDX-License-Identifier: Apache-2.0
"""Binding and first-access outcomes for a fixed Itanium TLS initializer."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

HOOK = "_ZTH7cpp_tls"
WITNESSES = (
    "elf-tls-initializer-required-binding",
    "tls-initializer-weak-first-access",
)


@dataclass(frozen=True, slots=True)
class Profile:
    dynamic: bool
    exports_hook: bool

    @property
    def name(self) -> str:
        return f"{'dynamic' if self.dynamic else 'constant'}-{'hook' if self.exports_hook else 'no-hook'}"

    @property
    def representative(self) -> Profile:
        return RELEASED if self.exports_hook else self

    @property
    def weak_first_access(self) -> int:
        return 0 if self.dynamic and not self.exports_hook else 83


RELEASED = Profile(True, True)
PROFILES = tuple(Profile(*axes) for axes in product((True, False), repeat=2))
REPRESENTATIVES = tuple(dict.fromkeys(profile.representative for profile in PROFILES))
