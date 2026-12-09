# SPDX-License-Identifier: Apache-2.0
"""Model fields carried by standalone module extensions."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..errors import SnapshotError
from ..model.availability import FactStatus
from ..model.fact import Fact
from .extension_fact_types import ExtensionFact
from .llvm_bitcode_facts import LLVM_BITCODE
from .sycl_extension_facts import STANDALONE_SPIRV

STANDALONE_MODULE_FACTS: tuple[tuple[str, ExtensionFact[Any]], ...] = (
    ("standalone_spirv", STANDALONE_SPIRV),
    ("llvm_bitcode", LLVM_BITCODE),
)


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
            label = (
                "standalone SPIR-V" if attr == "standalone_spirv" else "LLVM bitcode"
            )
            raise SnapshotError(f"snapshot's {label} inventory is unreadable")
