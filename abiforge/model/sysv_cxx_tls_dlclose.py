# SPDX-License-Identifier: Apache-2.0
"""One worker, one pending TLS destructor and an explicit glibc close."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-tls-pending-dlclose", "elf-tls-nodelete-retention")


@dataclass(frozen=True, slots=True)
class Profile:
    registered: bool
    nodelete: bool

    @property
    def name(self) -> str:
        return f"{'registered' if self.registered else 'skipped'}-{'nodelete' if self.nodelete else 'unloadable'}"

    @property
    def trace(self) -> tuple[int, ...]:
        held = int(self.registered or self.nodelete)
        # Event digits: 1 is the TLS destructor and 2 is the DSO finalizer.
        after_close = 0 if held else 2
        after_join = 1 if self.registered else after_close
        after_probe = after_join if self.nodelete or not self.registered else 12
        return held, after_close, after_join, held, after_probe, int(self.nodelete)


RELEASED = Profile(True, False)
PROFILES = tuple(Profile(*args) for args in product((True, False), (False, True)))
