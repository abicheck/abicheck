# SPDX-License-Identifier: Apache-2.0
"""Model fields carried by standalone module extensions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact
from .fortran_module_facts import FORTRAN_MODULE
from .llvm_bitcode_facts import LLVM_BITCODE
from .sycl_extension_facts import STANDALONE_SPIRV

__all__ = [
    "STANDALONE_MODULE_FACTS",
    "apply_standalone_modules",
    "refuse_flat_module_snapshot",
    "sync_standalone_modules",
]

STANDALONE_MODULE_FACTS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("standalone_spirv", STANDALONE_SPIRV),
    ("llvm_bitcode", LLVM_BITCODE),
    ("fortran_module", FORTRAN_MODULE),
)

_MODULE_LABELS = {
    "standalone_spirv": "Standalone SPIR-V",
    "llvm_bitcode": "LLVM bitcode",
    "fortran_module": "Fortran module",
}


def refuse_flat_module_snapshot(snapshot: Any) -> None:
    for attr, _ in STANDALONE_MODULE_FACTS:
        if getattr(snapshot, attr, None) is not None:
            raise SnapshotError(f"{_MODULE_LABELS[attr]} requires a sectioned snapshot")


def sync_standalone_modules(
    snapshot: Any, write: Callable[[Any, ExtensionFact[Any], Any], None]
) -> None:
    for attr, descriptor in STANDALONE_MODULE_FACTS:
        if (value := getattr(snapshot, attr, None)) is not None:
            write(snapshot, descriptor, value)


def apply_standalone_modules(
    snapshot: Any,
    read: Callable[[Any, ExtensionFact[Any]], Fact[Any]],
    *,
    binary_blocked: bool,
) -> None:
    for attr, descriptor in STANDALONE_MODULE_FACTS:
        module = read(snapshot, descriptor)
        if module.status is FactStatus.PRESENT:
            setattr(snapshot, attr, module.value)
        elif module.status is FactStatus.FAILED and not binary_blocked:
            raise SnapshotError(
                f"snapshot's {_MODULE_LABELS[attr]} inventory is unreadable"
            )
