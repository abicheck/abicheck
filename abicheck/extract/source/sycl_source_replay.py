# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Collect public source ABI separately for each supported DPC++ target."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, TypeVar

from ..compiler_driver import needs_sycl_host_only
from ..dpcpp_forwarding import (
    DPCPP_CUDA_TARGET,
    dpcpp_cuda_replay,
    dpcpp_cuda_target_alias,
    dpcpp_frontend_macros,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from ...buildsource.source_abi import SourceAbiSurface

_SPIR_TARGETS = frozenset({"spir64", "spir64_x86_64", "spir64_gen"})
_Unit = TypeVar("_Unit")


def collect_sycl_device_replay(
    surface: SourceAbiSurface,
    clang_bin: str,
    units: Iterable[tuple[_Unit, list[str], list[str]]],
    replay: Callable[[str, list[_Unit]], tuple[SourceAbiSurface, list[str]]],
    diagnostics: list[str],
) -> None:
    """Collect DPC++ projections for selected units, replay flags and original argv."""
    device_units: dict[str, list[_Unit]] = defaultdict(list)
    unavailable: dict[str, str] = {}
    for unit, flags, argv in units:
        if not needs_sycl_host_only(clang_bin, flags):
            continue
        targets = next(
            (
                flag.partition("=")[2]
                for flag in reversed(flags)
                if flag.startswith("-fsycl-targets=")
            ),
            "spir64",
        )
        cuda = dpcpp_cuda_replay(argv)
        unsupported_forwarding = (
            dpcpp_frontend_macros(argv).unsupported
            or cuda.unsupported_architecture
            or any(arg.startswith("-Xarch_") for arg in argv)
        )
        for target in dict.fromkeys(
            name.removesuffix("-unknown-unknown") or "(unspecified)"
            for name in targets.split(",")
        ):
            if target == DPCPP_CUDA_TARGET and cuda.architectures:
                projections = tuple(f"nvptx64@{arch}" for arch in cuda.architectures)
            elif cuda_alias := dpcpp_cuda_target_alias(target):
                projections = (cuda_alias,)
            elif target in _SPIR_TARGETS or (
                target.startswith("intel_gpu_") and target.isidentifier()
            ):
                projections = (target,)
            else:
                unavailable[target] = "unsupported target"
                continue
            for projection in projections:
                if unsupported_forwarding:
                    unavailable[projection] = (
                        "unsupported forwarding to device frontend"
                    )
                else:
                    device_units[projection].append(unit)
    if cuda_reason := unavailable.get(DPCPP_CUDA_TARGET):
        for projection in device_units:
            if projection.startswith("nvptx64@"):
                unavailable.setdefault(projection, cuda_reason)
    if unavailable:
        surface.coverage["sycl_device_unavailable"] = unavailable
        diagnostics.extend(
            f"source_abi: SYCL device {target}: {reason}"
            for target, reason in sorted(unavailable.items())
        )

    for target, selected in sorted(device_units.items()):
        device, replay_diagnostics = replay(target, selected)
        device.coverage["replay_scope"] = surface.coverage["replay_scope"]
        surface.sycl_device_targets[target] = device
        diagnostics.extend(
            f"source_abi: SYCL device {target}: {diag}" for diag in replay_diagnostics
        )
