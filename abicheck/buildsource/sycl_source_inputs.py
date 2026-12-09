# SPDX-License-Identifier: Apache-2.0
"""Adapt a recorded build and its source replay to SYCL device extraction."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..extract.compiler_driver import is_intel_sycl_driver
from ..extract.source.sycl_source_replay import collect_sycl_device_replay
from .source_extractors.clang import ClangSourceExtractor
from .source_extractors.compile_invocation import replayed_tokens_for

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from .build_evidence import BuildEvidence, CompileUnit
    from .source_abi import SourceAbiSurface
    from .source_extractors.base import SourceAbiExtractor
    from .source_replay import SourceAbiCache


def replay_sycl_device_sources(
    surface: SourceAbiSurface,
    build: BuildEvidence,
    extractor: SourceAbiExtractor,
    units: Sequence[CompileUnit],
    roots: Sequence[str],
    cache: SourceAbiCache | None,
    include_map: Mapping[str, Iterable[str]] | None,
) -> None:
    if not isinstance(extractor, ClangSourceExtractor) or not is_intel_sycl_driver(
        extractor.clang_bin
    ):
        return
    from .source_replay import run_source_replay

    def replay(
        target: str, selected: list[CompileUnit]
    ) -> tuple[SourceAbiSurface, list[str]]:
        device_units = [
            replace(
                unit,
                abi_relevant_flags=[*unit.abi_relevant_flags, "-fsycl-device-only"],
            )
            for unit in selected
        ]
        target_extractor = ClangSourceExtractor(
            clang_bin=extractor.clang_bin,
            compiler_binary=extractor.compiler_binary,
            timeout=extractor.timeout,
            sycl_device_target=target,
        )
        return run_source_replay(
            replace(build, compile_units=device_units),
            target_extractor,
            scope="full",  # The caller has already selected the translation units.
            public_header_roots=roots,
            cache=cache,
            include_map=include_map,
        )

    collect_sycl_device_replay(
        surface,
        extractor.clang_bin,
        (
            (unit, replayed_tokens_for(unit, extractor.compiler_binary), unit.argv)
            for unit in units
        ),
        replay,
        build.diagnostics,
    )
