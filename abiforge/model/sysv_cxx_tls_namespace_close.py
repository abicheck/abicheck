# SPDX-License-Identifier: Apache-2.0
"""One anchored glibc namespace with a pending thread destructor and reload."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product

from abiforge.model.sysv_cxx_tls_dlclose import Profile as Lifetime

WITNESSES = ("hidden-tls-dlmopen-close-and-reload",)
SCOPES = ("base", "new")


@dataclass(frozen=True, slots=True)
class Profile:
    scope: str
    registered: bool
    linked_nodelete: bool
    runtime_nodelete: bool

    @property
    def name(self) -> str:
        tls = "registered" if self.registered else "skipped"
        binary = "nodelete" if self.linked_nodelete else "unloadable"
        flag = "runtime-nodelete" if self.runtime_nodelete else "ordinary-open"
        return f"{self.scope}/{tls}-{binary}/{flag}"

    @property
    def representative(self) -> Profile:
        if self.scope == "new" and (
            self.registered or self.linked_nodelete or self.runtime_nodelete
        ):
            return replace(self, registered=True, runtime_nodelete=False)
        if self.linked_nodelete and not self.registered:
            return replace(self, runtime_nodelete=False)
        return self

    @property
    def trace(self) -> tuple[int, ...]:
        permanent = self.linked_nodelete or self.runtime_nodelete
        if self.scope == "new":
            # The worker exits through the base libc. The other libc's
            # pending registration keeps this DSO resident after join.
            life = Lifetime(False, self.registered or permanent).trace
        else:
            life = Lifetime(self.registered, permanent).trace
        base = int(self.scope == "base")
        return base, base, *life, life[5], life[4]

    @property
    def changed(self) -> bool:
        return (
            self.trace != Profile(self.scope, True, False, self.runtime_nodelete).trace
        )


PROFILES = tuple(
    Profile(*axes)
    for axes in product(SCOPES, (True, False), (False, True), (False, True))
)
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
