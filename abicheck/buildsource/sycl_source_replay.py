# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Collect public source ABI separately for each supported DPC++ target."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from typing import TYPE_CHECKING

from ..extract.compiler_driver import is_intel_sycl_driver, needs_sycl_host_only
from ..extract.dpcpp_forwarding import (
    DPCPP_CUDA_TARGET,
    dpcpp_cuda_replay,
    dpcpp_cuda_target_alias,
    dpcpp_frontend_macros,
)
from .source_extractors.clang import ClangSourceExtractor
from .source_extractors.compile_invocation import replayed_tokens_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from .build_evidence import BuildEvidence, CompileUnit
    from .source_abi import SourceAbiSurface
    from .source_extractors.base import SourceAbiExtractor
    from .source_replay import SourceAbiCache

_SPIR_TARGETS = frozenset({"spir64", "spir64_x86_64", "spir64_gen"})


def collect_sycl_device_replay(
    surface: SourceAbiSurface,
    build: BuildEvidence,
    extractor: SourceAbiExtractor,
    units: Sequence[CompileUnit],
    roots: Sequence[str],
    cache: SourceAbiCache | None,
    include_map: Mapping[str, Iterable[str]] | None,
) -> None:
    """Replay the same selected TUs, keeping device evidence separate from ELF."""
    if not isinstance(extractor, ClangSourceExtractor) or not is_intel_sycl_driver(
        extractor.clang_bin
    ):
        return
    from .source_replay import run_source_replay

    device_units: dict[str, list[CompileUnit]] = defaultdict(list)
    unavailable: dict[str, str] = {}
    for unit in units:
        flags = replayed_tokens_for(unit, extractor.compiler_binary)
        if not needs_sycl_host_only(extractor.clang_bin, flags):
            continue
        targets = next(
            (
                flag.partition("=")[2]
                for flag in reversed(flags)
                if flag.startswith("-fsycl-targets=")
            ),
            "spir64",
        )
        device_unit = replace(
            unit, abi_relevant_flags=[*unit.abi_relevant_flags, "-fsycl-device-only"]
        )
        cuda = dpcpp_cuda_replay(unit.argv)
        unsupported_forwarding = (
            dpcpp_frontend_macros(unit.argv).unsupported
            or cuda.unsupported_architecture
            or any(arg.startswith("-Xarch_") for arg in unit.argv)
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
                    device_units[projection].append(device_unit)
    if cuda_reason := unavailable.get(DPCPP_CUDA_TARGET):
        for projection in device_units:
            if projection.startswith("nvptx64@"):
                unavailable.setdefault(projection, cuda_reason)
    if unavailable:
        surface.coverage["sycl_device_unavailable"] = unavailable
        build.diagnostics.extend(
            f"source_abi: SYCL device {target}: {reason}"
            for target, reason in sorted(unavailable.items())
        )

    for target, selected in sorted(device_units.items()):
        target_extractor = ClangSourceExtractor(
            clang_bin=extractor.clang_bin,
            compiler_binary=extractor.compiler_binary,
            timeout=extractor.timeout,
            sycl_device_target=target,
        )
        device, diagnostics = run_source_replay(
            replace(build, compile_units=selected),
            target_extractor,
            scope="full",  # the caller has already applied the requested TU scope
            public_header_roots=roots,
            cache=cache,
            include_map=include_map,
        )
        device.coverage["replay_scope"] = surface.coverage["replay_scope"]
        surface.sycl_device_targets[target] = device
        build.diagnostics.extend(
            f"source_abi: SYCL device {target}: {diag}" for diag in diagnostics
        )
