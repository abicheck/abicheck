# SPDX-License-Identifier: Apache-2.0
"""Apply compiler probes to a Clang AST under its original parse options."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....storage.derived_ast import carries_superseded_ast
from ...cache_dep_manifest import DepManifest
from ...compiler_driver import is_adaptivecpp_driver
from ..ast_config import clang_module_input
from .c_target_vector_probe import record_c_target_vector_widths
from .c_typeof_probe import record_c_typeof_declarators
from .c_union_transport_probe import record_c_union_arguments
from .cxx_deleted_transport import record_deleted_arguments
from .i386_transport import record_i386_calls
from .literal_constant_probe import VALUES_KEY, record_literal_values
from .macro_probe import record_integer_macros
from .module_import_targets import record_import_targets
from .noexcept_observations import record_noexcept_values
from .template_base_probe import record_template_base_witnesses
from .template_default_values import bind_default_constants


def record_header_probes(
    root: dict[str, Any],
    headers: list[Path],
    command: Callable[[Path], list[str]],
    run_ast: Callable[..., subprocess.CompletedProcess[str]],
    manifest: DepManifest | None,
    *,
    clang_bin: str,
    force_cpp: bool,
    ordinary_driver: bool,
    pruning_roots: tuple[str, ...] | None,
    include_roots: tuple[str, ...],
) -> None:
    if carries_superseded_ast(root):
        return
    if (
        ordinary_driver
        and manifest is not None
        and clang_module_input(headers) is None
        and not is_adaptivecpp_driver(clang_bin)
    ):
        record_integer_macros(
            root, headers, command, manifest, integers=bool(pruning_roots)
        )
    if not force_cpp:
        if ordinary_driver:
            record_c_typeof_declarators(root, headers, command, run_ast, manifest)
            record_c_target_vector_widths(root, headers, command, run_ast, manifest)
            record_c_union_arguments(root, headers, command, manifest)
            if manifest is not None:
                record_literal_values(
                    root, headers, command, run_ast, manifest, cxx=False
                )
            record_i386_calls(root, headers, command, manifest)
        return
    if ordinary_driver:
        record_c_target_vector_widths(
            root, headers, command, run_ast, manifest, cxx=True
        )
    ordinary_manifest = manifest if ordinary_driver else None
    record_noexcept_values(root, headers, command, run_ast, ordinary_manifest)
    if ordinary_manifest is None:
        return
    record_literal_values(root, headers, command, run_ast, ordinary_manifest)
    bind_default_constants(root, root.get(VALUES_KEY) or {})
    record_import_targets(root, headers, command, run_ast, ordinary_manifest)
    if clang_module_input(headers) is None and not is_adaptivecpp_driver(clang_bin):
        record_deleted_arguments(root, headers, command, ordinary_manifest)
        record_template_base_witnesses(
            root,
            headers,
            pruning_roots or tuple(map(str, headers)),
            command,
            run_ast,
            ordinary_manifest,
            include_roots=include_roots,
        )
