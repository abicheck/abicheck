"""Bound the external C++ TLS initialization switch for each translation unit."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

INIT = "-fextern-tls-init"
NO_INIT = "-fno-extern-tls-init"
ORDERS = ((), (INIT,), (NO_INIT,), (INIT, NO_INIT), (NO_INIT, INIT))


@dataclass(frozen=True)
class Profile:
    dynamic: bool
    provider_flags: tuple[str, ...]
    client_flags: tuple[str, ...]

    @property
    def name(self) -> str:
        kind = "dynamic" if self.dynamic else "constant"
        return "--".join(
            (
                kind,
                *(
                    "+".join(order) or "default"
                    for order in (self.provider_flags, self.client_flags)
                ),
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.provider_flags, *self.client_flags)))

    @property
    def client_uses_hook(self) -> bool:
        return self.client_flags[-1:] != (NO_INIT,)


PROFILES = tuple(Profile(*args) for args in product((False, True), ORDERS, ORDERS))


def minimum_cover() -> dict[Profile, Profile]:
    selected: dict[tuple[bool, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (profile.dynamic, profile.client_uses_hook), profile
        )
        for profile in PROFILES
    }
