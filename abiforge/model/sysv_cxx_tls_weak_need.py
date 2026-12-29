# SPDX-License-Identifier: Apache-2.0
"""Bounded GNU version admission and TLS initialization/teardown observations."""

from __future__ import annotations

from itertools import product

from abiforge.model.sysv_cxx_tls_hook_versions import PROVIDERS, RELEASED, Provider

WITNESSES = ("elf-tls-weak-version-need-gate", "elf-tls-weak-version-need-lifecycle")
WITHOUT_REGISTRATION = Provider(
    "legacy-without-registration", RELEASED.default, RELEASED.bindings, RELEASED.nodes
)
VARIANTS = (*PROVIDERS, WITHOUT_REGISTRATION)
CLIENTS = tuple(product((False, True), (False, True)))


def client_name(weak_need: bool, weak_import: bool) -> str:
    need = "weak-need" if weak_need else "hard-need"
    binding = "weak-import" if weak_import else "strong-import"
    return f"{need}-{binding}"


def trace(provider: Provider, weak_need: bool, weak_import: bool) -> tuple[int, ...]:
    # Exit, first/repeated TLS access, worker destructor count, version warning.
    warned = int(weak_need and 1 not in provider.nodes)
    if not weak_need and 1 not in provider.nodes:
        return 1, -1, -1, -1, 0
    if 1 in provider.bindings:
        return 0, 83, 83, int(provider != WITHOUT_REGISTRATION), 0
    if weak_import:
        return 0, 0, 0, 0, warned
    return 127, -1, -1, -1, warned
