# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Resolve the single-pair ``compare`` request from already-parsed inputs.

The ``compare`` front end parses its options and the project config, then
hands the resolved values here. :func:`build_pair_session_request` states
them as the typed :class:`~abicheck.workflows.compare.session_request.PairSessionRequest`
the session runs on. It is a pure mapping: no Click context, no I/O, and no
policy decision -- the session owns every one of those. Keeping it here means
the request a single pair is judged by can be built and tested without the
command line.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..dump.project_config import DumpDebugConfig
from .session_request import (
    PairCompileInputs,
    PairEvidenceInputs,
    PairHeaderInputs,
    PairOperands,
    PairPolicyInputs,
    PairSessionRequest,
    ProjectContext,
)

if TYPE_CHECKING:
    from ..extraction import DumpManifest

__all__ = ["build_pair_session_request"]


def build_pair_session_request(
    *,
    old_input: Path,
    new_input: Path,
    old_version: str,
    new_version: str,
    headers: tuple[Path, ...],
    old_headers_only: tuple[Path, ...],
    new_headers_only: tuple[Path, ...],
    includes: tuple[Path, ...],
    old_includes_only: tuple[Path, ...],
    new_includes_only: tuple[Path, ...],
    exclude_headers: Sequence[str] | None,
    include_labels: dict[Path, str] | None,
    old_manifest_obj: DumpManifest | None,
    new_manifest_obj: DumpManifest | None,
    lang: str,
    lang_explicit: bool,
    header_backend: str,
    old_header_backend: str | None,
    new_header_backend: str | None,
    sysroot: Path | None,
    nostdinc: bool,
    gcc_options: str | None,
    compiler_path: str | None,
    compiler_prefix: str | None,
    compiler_option_tokens: tuple[str, ...],
    defines: tuple[str, ...],
    frontend_context: str,
    config_overrides: Mapping[str, object] | None,
    debug: DumpDebugConfig,
    old_debug_roots: Sequence[Path],
    new_debug_roots: Sequence[Path],
    depth: str | None,
    old_sources: Path | None,
    new_sources: Path | None,
    old_build_info: Path | None,
    new_build_info: Path | None,
    probe_matrix_old: Path | None,
    probe_matrix_new: Path | None,
    since: str | None,
    changed_paths: tuple[str, ...],
    abi3: str | None,
    old_devel_package: Path | None,
    new_devel_package: Path | None,
    follow_deps: bool,
    search_paths: tuple[Path, ...],
    ld_library_path: str,
    include_dependencies: bool,
    policy: str,
    policy_file_path: Path | None,
    suppress: Path | tuple[Path, ...] | None,
    severity_preset: str | None,
    pack_paths: tuple[Path, ...],
    policy_selected_by: str | None,
    policy_selected_path: Path | None,
    policy_selected_sha: str | None,
    contract_mode: str | None,
    contract_evaluation: bool,
    acknowledgments: Path | None,
    diagnostic_comparison: bool,
    require_same_generation: bool,
    config: Path | None,
    cfg_path: Path | None,
    project_cfg: Any,
    resolved_cfg: Any,
    cfg_sha: str | None,
    stated_options: frozenset[str],
) -> PairSessionRequest:
    """State one resolved single-pair ``compare`` as a :class:`PairSessionRequest`.

    Every argument is a value the front end has already read or resolved;
    ``None`` for an optional collection is normalised here exactly as the
    session expects (an absent ``exclude_headers`` is an empty tuple, an
    absent ``config_overrides`` an empty mapping).
    """
    return PairSessionRequest(
        operands=PairOperands(old_input, new_input, old_version, new_version),
        headers=PairHeaderInputs(
            headers=headers,
            old_headers=old_headers_only,
            new_headers=new_headers_only,
            includes=includes,
            old_includes=old_includes_only,
            new_includes=new_includes_only,
            exclude_headers=tuple(exclude_headers or ()),
            include_labels=include_labels,
            old_dump_manifest=old_manifest_obj,
            new_dump_manifest=new_manifest_obj,
        ),
        compile=PairCompileInputs(
            lang=lang,
            lang_explicit=lang_explicit,
            header_backend=header_backend,
            old_header_backend=old_header_backend,
            new_header_backend=new_header_backend,
            sysroot=sysroot,
            nostdinc=nostdinc,
            gcc_options=gcc_options,
            compiler_path=compiler_path,
            compiler_prefix=compiler_prefix,
            compiler_option_tokens=compiler_option_tokens,
            defines=defines,
            frontend_context=frontend_context,
            config_overrides=config_overrides or {},
        ),
        evidence=PairEvidenceInputs(
            debug=debug,
            old_debug_roots=tuple(old_debug_roots),
            new_debug_roots=tuple(new_debug_roots),
            depth=depth,
            old_sources=old_sources,
            new_sources=new_sources,
            old_build_info=old_build_info,
            new_build_info=new_build_info,
            probe_matrix_old=probe_matrix_old,
            probe_matrix_new=probe_matrix_new,
            since=since,
            changed_paths=changed_paths,
            abi3=abi3,
            old_devel_package=old_devel_package,
            new_devel_package=new_devel_package,
            follow_deps=follow_deps,
            search_paths=search_paths,
            ld_library_path=ld_library_path,
            include_dependencies=include_dependencies,
        ),
        policy=PairPolicyInputs(
            policy=policy,
            policy_file_path=policy_file_path,
            suppress=suppress,
            severity_preset=severity_preset,
            pack_paths=pack_paths,
            policy_selected_by=policy_selected_by,
            policy_selected_path=policy_selected_path,
            policy_selected_sha=policy_selected_sha,
            contract_mode=contract_mode,
            contract_evaluation=contract_evaluation,
            acknowledgments=acknowledgments,
            diagnostic_comparison=diagnostic_comparison,
            require_same_generation=require_same_generation,
        ),
        project=ProjectContext(config, cfg_path, project_cfg, resolved_cfg, cfg_sha),
        stated_options=stated_options,
    )
