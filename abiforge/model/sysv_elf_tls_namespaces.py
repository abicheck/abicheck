# SPDX-License-Identifier: Apache-2.0
"""TLS binding of two providers in bounded glibc link-map namespaces."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product

from abiforge.model.sysv_elf_tls_interposition import MODES, SIDES

WITNESSES = ("elf-tls-dlmopen-namespace-isolation",)
SCOPES = ("base", "new-shared", "new-isolated")


@dataclass(frozen=True, slots=True)
class Profile:
    scope: str
    first: str
    left: str
    right: str

    @property
    def name(self) -> str:
        return f"{self.scope}/{self.first}/{self.left}-{self.right}"

    @property
    def representative(self) -> Profile:
        return replace(
            self,
            left="default" if self.left == "functions" else self.left,
            right="default" if self.right == "functions" else self.right,
        )

    @property
    def trace(self) -> tuple[int, ...]:
        same_namespace = self.scope != "new-isolated"
        trailing = self.right if self.first == "left" else self.left
        if same_namespace and trailing != "symbolic":
            initial = 17 if self.first == "left" else 29
            tls = (1, initial, initial, 59, 59)
        else:
            tls = (0, 17, 29, 41, 59)
        # Namespace placement, main observations, worker initial values,
        # and original main values after the worker exits.
        return (
            int(self.scope == "base"),
            int(same_namespace),
            *tls,
            *tls[:3],
            *tls[3:],
        )

    @property
    def changed(self) -> bool:
        return self.trace != replace(self, left="default", right="default").trace


PROFILES = tuple(Profile(*args) for args in product(SCOPES, SIDES, MODES, MODES))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
