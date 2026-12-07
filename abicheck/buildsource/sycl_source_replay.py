# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Collect the device-side public source ABI of a DPC++ SPIR64 build."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..extract.compiler_driver import is_intel_sycl_driver, needs_sycl_host_only
from .source_extractors.clang import ClangSourceExtractor
from .source_extractors.compile_invocation import replayed_tokens_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from .build_evidence import BuildEvidence, CompileUnit
    from .source_abi import SourceAbiSurface
    from .source_extractors.base import SourceAbiExtractor
    from .source_replay import SourceAbiCache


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

    device_units = []
    unsupported_targets = set()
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
        if targets not in {"spir64", "spir64-unknown-unknown"}:
            unsupported_targets.add(targets)
            continue
        device_units.append(
            replace(
                unit,
                abi_relevant_flags=[*unit.abi_relevant_flags, "-fsycl-device-only"],
            )
        )
    if unsupported_targets:
        detail = (
            f"unsupported SYCL device replay targets {sorted(unsupported_targets)!r}"
        )
        surface.coverage["sycl_device_replay_unavailable"] = detail
        build.diagnostics.append(f"source_abi: {detail}")
    if not device_units:
        return

    device, diagnostics = run_source_replay(
        replace(build, compile_units=device_units),
        extractor,
        scope="full",  # the caller has already applied the requested TU scope
        public_header_roots=roots,
        cache=cache,
        include_map=include_map,
    )
    device.coverage["replay_scope"] = surface.coverage["replay_scope"]
    surface.sycl_spir64 = device
    build.diagnostics.extend(
        f"source_abi: SYCL device spir64: {diag}" for diag in diagnostics
    )
